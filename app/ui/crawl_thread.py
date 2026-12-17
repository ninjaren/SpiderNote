"""背景執行緒：在視窗之外執行爬取，避免畫面卡住。

爬蟲的回呼是在背景執行緒被呼叫的，不能直接操作視窗元件，
所以改成發出 Qt 訊號（signal），由 Qt 安全地轉到主執行緒處理。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from app.core.models import CrawlResult


class CrawlThread(QThread):
    """執行一次爬取。完成後發出 crawl_done（含結果）。"""

    progress = Signal(str)  # 進度訊息
    page_found = Signal(object)  # 成功爬到一頁（CrawledPage）
    error_found = Signal(object)  # 失敗或略過一頁（CrawlError）
    crawl_done = Signal(object)  # CrawlResult
    crawl_failed = Signal(str)  # 未預期的例外訊息

    def __init__(self, crawler_factory, config, url: str, parent=None):
        super().__init__(parent)
        # 把本執行緒的訊號當作爬蟲的回呼：爬蟲在背景呼叫 emit，
        # 訊號連到主執行緒的槽函式時，Qt 會自動排隊到主執行緒執行（執行緒安全）
        self._crawler = crawler_factory(
            config,
            on_progress=self.progress.emit,
            on_page=self.page_found.emit,
            on_error=self.error_found.emit,
        )
        self._url = url

    def stop(self) -> None:
        """要求爬蟲停止（爬蟲內部用執行緒安全的 Event，可從主執行緒呼叫）。"""
        self._crawler.stop()

    def run(self) -> None:
        """QThread 的進入點：start() 之後會在新執行緒執行這個函式。"""
        try:
            result: CrawlResult = self._crawler.crawl(self._url)
        except Exception as e:  # 不讓背景執行緒的例外直接消失，轉成訊號顯示在畫面
            self.crawl_failed.emit(f"{type(e).__name__}: {e}")
            return
        self.crawl_done.emit(result)
