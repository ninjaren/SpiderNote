"""四個擴充點的介面定義。

新增實作時只要符合這裡的方法簽名（結構相符即可，不必繼承），
再用 registry 登記名稱，就能被設定檔與介面選用。

四個擴充點：
- Fetcher     抓取器：把網頁拿回來（一般 HTTP、瀏覽器…）
- Extractor   擷取器：把網頁原始碼轉成文字與連結
- LLMProvider LLM 供應商：把文字整理過（Ollama、其他雲端服務…）
- Exporter    匯出器：把文字存成檔案（PDF、MD、TXT…）
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Protocol, runtime_checkable

from .models import FetchResult, PageContent


@dataclass
class FetchPolicy:
    """爬蟲交給抓取器的「規則包」。

    抓取器只負責把網頁拿回來，所有安全與禮貌規則（SSRF 檢查、同網站限制、
    robots.txt、請求間隔）都由爬蟲服務透過這些回呼統一執行，
    這樣每個抓取器實作都不必（也不能）自己決定要不要遵守。
    """

    # 每次要導覽到某網址前呼叫（含重新導向的每一跳）；不允許時丟出 FetchError
    check_navigation: Callable[[str], None]
    # 實際送出請求前呼叫，會依設定等待請求間隔；使用者按停止時丟出 FetchError
    wait_turn: Callable[[str], None]
    # 子資源（腳本、XHR 等）是否可請求；用於瀏覽器類抓取器攔截內網請求
    is_safe: Callable[[str], bool]
    timeout: float  # 逾時秒數
    max_bytes: int  # 單頁大小上限
    user_agent: str  # 對外表明身分的 User-Agent，讓網站管理者知道是誰在爬


@runtime_checkable
class Fetcher(Protocol):
    """抓取器：給網址，回傳網頁原始碼。失敗時丟出 FetchError。"""

    def fetch(self, url: str, policy: FetchPolicy) -> FetchResult: ...

    def close(self) -> None:
        """釋放資源（連線、瀏覽器等）。爬取結束時會呼叫。"""
        ...


@runtime_checkable
class Extractor(Protocol):
    """擷取器：把網頁原始碼轉成標題、純文字與連結。"""

    def extract(self, content: bytes | str, url: str) -> PageContent: ...


@runtime_checkable
class LLMProvider(Protocol):
    """LLM 供應商：依指令整理文字。"""

    def list_models(self) -> list[str]:
        """列出可用的模型名稱；同時用來確認連線。連不上時丟出 LLMError。"""
        ...

    def generate(
        self,
        instruction: str,
        text: str,
        on_chunk: Callable[[str], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> str:
        """回傳整理後的文字。

        on_chunk 用於串流輸出（每收到一段就呼叫）；
        cancel 被設定時應盡快中止並丟出 LLMCancelled；其他失敗丟出 LLMError。
        """
        ...


@runtime_checkable
class Exporter(Protocol):
    """匯出器：把文字內容存成檔案。內建 PDF / MD / TXT。"""

    extension: str  # 副檔名，例如 ".pdf"
    label: str  # 檔案對話框顯示的名稱，例如 "PDF 文件"

    def export(self, content: str, path: str) -> None:
        """把 content 寫到 path；失敗時丟出 ExportError。"""
        ...
