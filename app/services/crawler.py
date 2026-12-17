"""爬蟲服務：從起始網址出發，以廣度優先方式爬取同網站的所有子頁面文字。

本類別只負責「流程與規則」，實際抓取與解析交給插件：
- 抓取器（Fetcher）：把網頁拿回來
- 擷取器（Extractor）：把網頁轉成文字與連結
規則（對應 GOAL.md 風險評估）：
- 只爬同一個網站，且有「深度」與「頁數」上限
- 請求之間強制間隔，並遵守 robots.txt 與 Crawl-delay
- 每次導覽（含重新導向）都做 SSRF 安全檢查
- 可由外部隨時要求停止（供視窗介面的「停止」按鈕使用）
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable
from urllib.parse import urlsplit

import requests

from app.core.errors import FetchError, PluginNotFoundError
from app.core.interfaces import Extractor, Fetcher, FetchPolicy
from app.core.models import (
    CrawlConfig,
    CrawledPage,
    CrawlError,
    CrawlResult,
    FetchResult,
    PageContent,
)
from app.core.registry import extractors, fetchers
from app.core.url_utils import (
    has_skipped_extension,
    is_safe_url,
    is_same_site,
    is_under_path,
    matches_pattern,
    normalize_url,
    scope_prefix,
)
from app.plugins import load_builtin_plugins

from .robots import RobotsChecker

# 對外自我介紹：「產品名/版本 (+專案網址)」是爬蟲的慣例格式。
# 網站管理者在日誌裡看到這串字，就能找到專案頁面了解是誰、為什麼在爬，也知道怎麼聯絡或要求停止。
# 注意：robots.txt 比對只看 "/" 之前的產品名（SpiderNote），所以網站可以用 User-agent: SpiderNote 專門管我們
USER_AGENT = "SpiderNote/0.1 (+https://github.com/ninjaren/SpiderNote)"
MAX_CRAWL_DELAY = 10.0  # 就算 robots.txt 要求更久，也最多等這麼多秒


class Crawler:
    """網站爬蟲。

    用法：
        crawler = Crawler(CrawlConfig(), on_progress=print)
        result = crawler.crawl("https://example.com")
    其他執行緒可呼叫 crawler.stop() 要求中止。

    測試時可傳入假的 fetcher / extractor 取代註冊表中的實作。
    """

    def __init__(
        self,
        config: CrawlConfig | None = None,
        on_progress: Callable[[str], None] | None = None,
        on_page: Callable[[CrawledPage], None] | None = None,
        on_error: Callable[[CrawlError], None] | None = None,
        fetcher: Fetcher | None = None,
        fallback_fetcher: Fetcher | None = None,
        extractor: Extractor | None = None,
    ):
        load_builtin_plugins()  # 確保所有內建插件都已登記
        self.config = config or CrawlConfig()
        # 三個回呼都在爬蟲所在的執行緒被呼叫：進度文字、成功一頁、失敗一頁
        self._on_progress = on_progress or (lambda msg: None)
        self._on_page = on_page or (lambda page: None)
        self._on_error = on_error or (lambda err: None)
        self._stop_event = threading.Event()
        self._last_request_time = 0.0

        # 外部傳入的插件實例（主要給測試用）；沒傳就在 crawl() 時依設定名稱建立
        self._injected_fetcher = fetcher
        self._injected_fallback = fallback_fetcher
        self._injected_extractor = extractor

        self._fetcher: Fetcher | None = None
        self._fallback: Fetcher | None = None
        self._extractor: Extractor | None = None
        self._robots: RobotsChecker | None = None
        self._robots_session: requests.Session | None = None
        self._safe_cache: dict[str, bool] = {}  # 網址主機 -> 是否安全（DNS 結果快取）
        self._prefix: str | None = None  # 路徑範圍前綴，crawl 開始時依起始網址決定

    # ------------------------------------------------------------------
    # 對外介面
    # ------------------------------------------------------------------
    def stop(self) -> None:
        """要求爬蟲盡快停止（可從任何執行緒呼叫）。"""
        self._stop_event.set()

    def crawl(self, start_url: str) -> CrawlResult:
        """從 start_url 開始爬取，回傳所有頁面的文字。"""
        self._stop_event.clear()
        result = CrawlResult()

        # 使用者可能沒打 https://，自動補上
        if "://" not in start_url:
            start_url = "https://" + start_url.strip()
        start = normalize_url(start_url)
        if not start:
            result.errors.append(CrawlError(start_url, "網址格式不正確"))
            return result

        safe, reason = is_safe_url(start, self.config.allow_private)
        if not safe:
            result.errors.append(CrawlError(start, reason))
            return result

        try:
            self._setup()
        except PluginNotFoundError as e:
            result.errors.append(CrawlError(start, str(e)))
            return result

        try:
            self._crawl_loop(start, result)
        finally:
            self._teardown()  # 無論成功失敗都要釋放瀏覽器、連線等資源

        self._on_progress(
            f"完成：成功 {len(result.pages)} 頁，失敗／略過 {len(result.errors)} 頁"
        )
        return result

    # ------------------------------------------------------------------
    # 流程
    # ------------------------------------------------------------------
    def _crawl_loop(self, start: str, result: CrawlResult) -> None:
        policy = self._make_policy(start)
        self._prefix = scope_prefix(start) if self.config.stay_in_path else None
        if self._prefix:
            self._on_progress(f"範圍：只爬 {self._prefix} 底下的頁面")

        # 廣度優先：queue 內放 (網址, 深度)
        # 廣度優先的好處：先爬離起始頁近的頁面，就算頁數上限先到，拿到的也是最重要的頁面
        queue: deque[tuple[str, int]] = deque([(start, 0)])
        seen: set[str] = {start}  # 已排入佇列的網址，避免重複爬取

        # 兩個結束條件：沒有待爬網址了，或已達頁數上限
        while queue and len(result.pages) < self.config.max_pages:
            if self._stop_event.is_set():  # 每一頁開始前檢查使用者是否按了停止
                result.stopped = True
                return

            url, depth = queue.popleft()
            self._on_progress(f"[{len(result.pages) + 1}/{self.config.max_pages}] 爬取：{url}")

            try:
                fetched, page = self._fetch_and_extract(url, policy)
            except FetchError as e:
                # 單頁失敗不影響其他頁：記錄原因後繼續下一頁
                if self._stop_event.is_set():  # 若是因為使用者停止才失敗，不算錯誤
                    result.stopped = True
                    return
                error = CrawlError(url, str(e))
                result.errors.append(error)
                self._on_error(error)
                self._on_progress(f"  略過：{e}")
                continue

            seen.add(fetched.final_url)  # 重新導向後的最終網址也標記為已見過
            # 連結本身在範圍內，但重新導向後跑出範圍的頁面也要略過（起始頁除外）
            if depth > 0 and not self._in_scope(fetched.final_url):
                error = CrawlError(url, "導向到範圍之外，已略過")
                result.errors.append(error)
                self._on_error(error)
                continue
            crawled = CrawledPage(fetched.final_url, depth, page.title, page.text, page.link_items)
            result.pages.append(crawled)
            self._on_page(crawled)

            # 還沒到深度上限才繼續找子連結
            if depth < self.config.max_depth:
                self._enqueue_links(page, start, depth, queue, seen)

    def _fetch_and_extract(
        self, url: str, policy: FetchPolicy
    ) -> tuple[FetchResult, PageContent]:
        """抓取並解析一頁；文字太少時嘗試用備援抓取器（動態網頁）重抓。"""
        fetched = self._fetcher.fetch(url, policy)
        page = self._extractor.extract(fetched.content, fetched.final_url)

        # 文字太少常見於「空殼 HTML + JavaScript 渲染」的網站，改用瀏覽器重抓
        if self._fallback and len(page.text) < self.config.min_text_chars:
            self._on_progress("  文字過少，疑似需要 JavaScript 渲染，改用備援抓取器重試")
            try:
                fetched2 = self._fallback.fetch(url, policy)
                page2 = self._extractor.extract(fetched2.content, fetched2.final_url)
                # 備援抓到更多文字才採用，否則維持原本結果
                if len(page2.text) > len(page.text):
                    return fetched2, page2
            except FetchError as e:
                if self._stop_event.is_set():
                    raise
                self._on_progress(f"  備援抓取器失敗：{e}")
                if e.fatal:  # 環境問題（未安裝等），後面的頁面不必再試
                    self._fallback.close()
                    self._fallback = None
        return fetched, page

    def _enqueue_links(
        self,
        page: PageContent,
        start: str,
        depth: int,
        queue: deque[tuple[str, int]],
        seen: set[str],
    ) -> None:
        """把頁面中符合條件的新連結加入佇列。"""
        for link in page.links:
            if link in seen:
                continue
            if not is_same_site(link, start):
                continue  # 只爬同網站
            if has_skipped_extension(link):
                continue  # 圖片、壓縮檔等
            if not self._in_scope(link):
                continue  # 不在使用者指定的範圍內（靜默略過，不算失敗）
            seen.add(link)
            queue.append((link, depth + 1))

    def _in_scope(self, url: str) -> bool:
        """網址是否在使用者指定的範圍內：路徑前綴、包含規則、排除規則。"""
        cfg = self.config
        if not is_under_path(url, self._prefix):
            return False
        if cfg.include and not any(matches_pattern(url, p) for p in cfg.include):
            return False
        return not any(matches_pattern(url, p) for p in cfg.exclude)

    # ------------------------------------------------------------------
    # 準備與收尾
    # ------------------------------------------------------------------
    def _setup(self) -> None:
        """依設定取得抓取器、擷取器與 robots 檢查器。"""
        cfg = self.config
        self._fetcher = self._injected_fetcher or fetchers.create(cfg.fetcher)
        self._extractor = self._injected_extractor or extractors.create(cfg.extractor)

        # 備援抓取器是選配：建不起來就停用，不影響主要流程
        self._fallback = self._injected_fallback
        if self._fallback is None and cfg.js_fallback and cfg.js_fallback != cfg.fetcher:
            try:
                self._fallback = fetchers.create(cfg.js_fallback)
            except PluginNotFoundError:
                self._on_progress(f"找不到備援抓取器「{cfg.js_fallback}」，已停用動態網頁備援")

        # robots.txt 用獨立的 Session 下載，與抓取器各自管理連線
        self._robots_session = requests.Session()
        self._robots = RobotsChecker(self._robots_session, USER_AGENT, cfg.timeout)

    def _teardown(self) -> None:
        for fetcher in (self._fetcher, self._fallback):
            if fetcher is not None:
                fetcher.close()
        if self._robots_session is not None:
            self._robots_session.close()
        self._fetcher = self._fallback = self._extractor = None
        self._robots = self._robots_session = None

    # ------------------------------------------------------------------
    # 規則（透過 FetchPolicy 交給抓取器執行）
    # ------------------------------------------------------------------
    def _make_policy(self, start: str) -> FetchPolicy:
        def check_navigation(url: str) -> None:
            """每次導覽前的完整檢查：安全性 → 同網站 → robots.txt。任一項不過就丟出 FetchError。"""
            if not self._is_safe(url):
                # 理由用 is_safe_url 再取一次，讓使用者看到具體原因
                raise FetchError(is_safe_url(url, self.config.allow_private)[1])
            if not is_same_site(url, start):
                raise FetchError("導向到其他網站，已略過")
            if self.config.respect_robots and not self._robots.can_fetch(url):
                raise FetchError("robots.txt 不允許爬取")

        return FetchPolicy(
            check_navigation=check_navigation,
            wait_turn=self._wait_turn,
            is_safe=self._is_safe,
            timeout=self.config.timeout,
            max_bytes=self.config.max_bytes,
            user_agent=USER_AGENT,
        )

    def _is_safe(self, url: str) -> bool:
        """SSRF 檢查（以主機為單位快取，避免瀏覽器大量子請求時重複查 DNS）。"""
        key = urlsplit(url).hostname or url
        if key not in self._safe_cache:
            self._safe_cache[key] = is_safe_url(url, self.config.allow_private)[0]
        return self._safe_cache[key]

    def _wait_turn(self, url: str) -> None:
        """確保與上一次請求間隔足夠久；等待期間若收到停止要求會立刻中止。"""
        delay = self.config.delay
        if self.config.respect_robots:
            site_delay = self._robots.crawl_delay(url)
            if site_delay:
                # 取「使用者設定」與「網站要求」中較大的；網站要求太誇張時以上限為準
                delay = max(delay, min(site_delay, MAX_CRAWL_DELAY))
        # 距離上次請求還差多久才夠間隔（monotonic 不受系統時間被調整影響）
        wait = self._last_request_time + delay - time.monotonic()
        if wait > 0:
            # 用 Event.wait 而不是 time.sleep：等待期間按停止可以立刻醒來
            self._stop_event.wait(wait)
        if self._stop_event.is_set():
            raise FetchError("使用者停止")
        self._last_request_time = time.monotonic()  # 記下這次請求時間，供下次計算
