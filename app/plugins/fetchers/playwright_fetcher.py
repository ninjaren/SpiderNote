"""Playwright 抓取器：用真實瀏覽器執行 JavaScript，適合動態渲染的網頁。

Playwright 是「選配」相依：沒安裝時本模組仍可正常匯入，
只有真正使用到才會丟出（fatal）FetchError，並提示安裝指令。
安裝方式：
    pip install playwright
    playwright install chromium

注意：Playwright 的 sync API 必須在建立它的同一個執行緒使用，
本類別會在第一次 fetch 時才啟動瀏覽器，也就是在爬蟲所在的執行緒內啟動。
"""

from __future__ import annotations

from urllib.parse import urljoin

from app.core.browser_env import configure_browser_path, is_frozen
from app.core.errors import FetchError
from app.core.interfaces import FetchPolicy
from app.core.models import FetchResult
from app.core.registry import fetchers

# 這些資源類型對取文字沒幫助，直接攔截以節省時間與流量
_BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet"}
_INSTALL_HINT = (
    "請到左下角「設定」按「下載動態網頁瀏覽器」" if is_frozen()
    else "請執行：pip install playwright，再執行：python -m playwright install chromium"
)


@fetchers.register("playwright")
class PlaywrightFetcher:
    """以真實的 Chromium 瀏覽器載入網頁（會執行 JavaScript），適合動態渲染的網站。

    比 requests 慢很多、也吃資源，所以通常只當「備援」：一般抓取得到的文字太少時才使用。
    """

    def __init__(self) -> None:
        self._pw = None  # Playwright 主物件
        self._browser = None  # Chromium 瀏覽器

    def _ensure_started(self) -> None:
        """第一次使用時才啟動瀏覽器（啟動很耗資源，沒用到就不啟動）。"""
        if self._browser is not None:
            return
        configure_browser_path()  # 打包成 exe 時，要先指定瀏覽器位置
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise FetchError(f"尚未安裝 Playwright。{_INSTALL_HINT}", fatal=True) from None

        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(headless=True)  # headless：不顯示瀏覽器視窗
        except Exception as e:
            # 瀏覽器沒裝或無法啟動：把已啟動的 Playwright 收乾淨，並標為 fatal 讓爬蟲不要再試
            self._pw.stop()
            self._pw = None
            raise FetchError(f"無法啟動瀏覽器（{_INSTALL_HINT}）：{e}", fatal=True) from e

    def fetch(self, url: str, policy: FetchPolicy) -> FetchResult:
        self._ensure_started()
        policy.check_navigation(url)
        policy.wait_turn(url)

        # 每次抓取用全新的無痕環境：沒有 cookie、沒有登入狀態、不下載檔案
        context = self._browser.new_context(
            user_agent=policy.user_agent,
            accept_downloads=False,
            service_workers="block",
        )
        try:
            page = context.new_page()
            # 攔截這個頁面發出的「所有」請求（含 JavaScript 自己發的），交給 _handle_route 檢查
            page.route("**/*", lambda route: self._handle_route(route, page, policy))
            # WebSocket 不會經過上面的 route：它是另一種連線，必須另外攔截，
            # 否則惡意頁面的 JavaScript 可以用 new WebSocket("ws://localhost:...") 連到本機服務
            page.route_web_socket("**/*", lambda ws: self._handle_websocket(ws, policy))

            try:
                resp = page.goto(url, timeout=policy.timeout * 1000, wait_until="load")
                # 等一下讓 JavaScript 把內容渲染出來；網路一直不靜止也不要卡住
                try:
                    page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass
            except FetchError:
                raise
            except Exception as e:
                raise FetchError(f"瀏覽器載入失敗：{type(e).__name__}") from e

            # 注意：resp 是「主文件」的回應，不是頁面渲染後的結果
            if resp is None or resp.status != 200:
                raise FetchError(f"HTTP {resp.status if resp else '無回應'}")
            if "html" not in resp.headers.get("content-type", "").lower():
                raise FetchError("不是 HTML")

            # 最終網址（可能經過導向或 JS 跳轉）也要通過檢查
            final_url = page.url
            policy.check_navigation(final_url)

            html = page.content()  # 取的是 JavaScript 執行完之後的 DOM，這正是用瀏覽器的目的
            if len(html.encode("utf-8")) > policy.max_bytes:
                raise FetchError("頁面超過大小上限")
            # 回傳 str（已解碼完成），擷取器不需再猜編碼
            return FetchResult(final_url, html)
        finally:
            context.close()  # 不論成功失敗都關閉，避免瀏覽器內累積分頁與記憶體

    @staticmethod
    def _handle_route(route, page, policy: FetchPolicy) -> None:
        """攔截瀏覽器發出的每個請求：擋掉不必要資源，並阻止存取內網。

        重新導向必須自己處理：若直接 continue_()，瀏覽器會在內部自動跟隨導向，
        導向到內網位址的請求在我們檢查之前就已經送出（實測會打到內部服務）。
        所以改用 route.fetch(max_redirects=0) 取得「原始回應」，先檢查 Location 再決定是否放行。
        """
        try:
            req = route.request
            # 「主頁面導覽」＝使用者要看的那頁本身（含導向）；其餘是圖片、腳本、XHR 等子請求
            is_main_navigation = req.is_navigation_request() and req.frame == page.main_frame
            if req.resource_type in _BLOCKED_RESOURCE_TYPES:
                route.abort()
                return
            if not policy.is_safe(req.url):
                route.abort()  # 頁面裡的 JavaScript 想連內網，直接擋下
                return
            if is_main_navigation:
                policy.check_navigation(req.url)  # 主頁面導覽要完整檢查（同網站、robots）

            response = route.fetch(max_redirects=0)
            if 300 <= response.status < 400:
                location = response.headers.get("location")
                target = urljoin(req.url, location) if location else None
                if target is None or not policy.is_safe(target):
                    route.abort()  # 導向到不允許的位址：不讓瀏覽器去請求
                    return
                if is_main_navigation:
                    policy.check_navigation(target)
            route.fulfill(response=response)  # 放行；導向目標會再次進入本函式被檢查
        except FetchError:
            route.abort()
        except Exception:
            # 頁面已關閉等情況，攔截失敗就放棄該請求
            try:
                route.abort()
            except Exception:
                pass

    @staticmethod
    def _handle_websocket(ws, policy: FetchPolicy) -> None:
        """攔截頁面開啟的 WebSocket：位址安全才轉送，否則直接關閉，連線不會送到對方。

        安全檢查只認 http(s)，所以先把 ws:// 換成 http://、wss:// 換成 https:// 再檢查
        （把開頭的 "ws" 換成 "http" 剛好兩種都適用）。
        """
        try:
            if policy.is_safe("http" + ws.url[2:]):
                ws.connect_to_server()  # 放行：之後的訊息由 Playwright 原樣轉送
            else:
                ws.close(code=1008, reason="blocked")  # 1008 = 違反政策
        except Exception:
            # 頁面已關閉等情況；保險起見盡量關掉這條連線，失敗就算了
            try:
                ws.close()
            except Exception:
                pass

    def close(self) -> None:
        """依序關閉瀏覽器與 Playwright；可重複呼叫。"""
        if self._browser is not None:
            self._browser.close()
            self._browser = None
        if self._pw is not None:
            self._pw.stop()
            self._pw = None
