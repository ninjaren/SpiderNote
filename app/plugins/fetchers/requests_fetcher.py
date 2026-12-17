"""requests 抓取器：輕量、快速，適合一般靜態網頁。"""

from __future__ import annotations

import requests

from app.core.errors import FetchError
from app.core.interfaces import FetchPolicy
from app.core.models import FetchResult
from app.core.registry import fetchers
from app.core.url_utils import normalize_url

MAX_REDIRECTS = 5  # 單一請求最多跟隨幾次重新導向，避免被導向迴圈困住
_REDIRECT_CODES = (301, 302, 303, 307, 308)  # 這些狀態碼代表「請改去 Location 指定的網址」


@fetchers.register("requests")
class RequestsFetcher:
    """以 requests 下載網頁。重新導向由本類別手動處理，每一跳都交給 policy 檢查。"""

    def __init__(self) -> None:
        # Session 會重用連線，連續爬同一個網站時比每次重新連線快
        self._session = requests.Session()

    def fetch(self, url: str, policy: FetchPolicy) -> FetchResult:
        current = url
        # 迴圈每繞一圈就是跟隨一次導向；第一圈是原始網址，所以是 MAX_REDIRECTS + 1 圈
        for _ in range(MAX_REDIRECTS + 1):
            # 安全、同網站、robots 檢查；不允許時會丟出 FetchError
            policy.check_navigation(current)
            policy.wait_turn(current)

            try:
                resp = self._session.get(
                    current,
                    timeout=policy.timeout,
                    headers={"User-Agent": policy.user_agent},
                    allow_redirects=False,  # 自己處理，才能逐跳檢查
                    stream=True,  # 先看標頭，再決定要不要下載內容
                )
            except requests.RequestException as e:
                raise FetchError(f"連線失敗：{type(e).__name__}") from e

            with resp:  # 離開區塊時一定會關閉連線，不論成功或丟出例外
                # 重新導向：取得新網址後回到迴圈開頭重新檢查
                if resp.status_code in _REDIRECT_CODES:
                    location = resp.headers.get("Location")
                    nxt = normalize_url(location, base=current) if location else None
                    if not nxt:
                        raise FetchError("無效的重新導向")
                    current = nxt
                    continue

                if resp.status_code != 200:
                    raise FetchError(f"HTTP {resp.status_code}")

                # 只處理 HTML
                ctype = resp.headers.get("Content-Type", "").lower()
                if "html" not in ctype:
                    raise FetchError(f"不是 HTML（{ctype or '未知類型'}）")

                return FetchResult(current, self._read_body(resp, policy.max_bytes))

        raise FetchError("重新導向次數過多")

    @staticmethod
    def _read_body(resp: requests.Response, limit: int) -> bytes:
        """分段讀取內容，超過大小上限就放棄，避免被超大檔案拖垮。"""
        # 伺服器若有誠實申報大小，就不必下載、直接拒絕（沒申報或說謊則靠下方逐段計數把關）
        declared = resp.headers.get("Content-Length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise FetchError("頁面超過大小上限")

        data = bytearray()
        try:
            for chunk in resp.iter_content(chunk_size=65536):
                data.extend(chunk)
                if len(data) > limit:
                    raise FetchError("頁面超過大小上限")
        except requests.RequestException as e:
            raise FetchError(f"讀取失敗：{type(e).__name__}") from e
        # 回傳 bytes 而不是 str：讓擷取器依 HTML 的 charset 自行判斷編碼，中文網頁較不會亂碼
        return bytes(data)

    def close(self) -> None:
        self._session.close()
