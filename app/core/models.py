"""資料模型：在各層之間傳遞的純資料結構（不含任何邏輯）。

這裡只放 dataclass，讓 core / plugins / services / ui 各層都能共用同一套資料格式，
而不必互相依賴對方的實作。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CrawlConfig:
    """爬取設定。外掛以「名稱」選擇，名稱對應註冊表中的登記項目。"""

    # ---- 規模限制：避免對網站造成過大負擔，也避免程式跑不完 ----
    max_depth: int = 2  # 從起始頁往下最多幾層（0 = 只爬起始頁）
    max_pages: int = 50  # 最多爬幾頁，達到就停止
    delay: float = 1.0  # 兩次請求之間至少間隔幾秒
    timeout: float = 15.0  # 單次請求逾時秒數
    max_bytes: int = 5 * 1024 * 1024  # 單頁最大下載大小（5MB），超過就放棄該頁

    # ---- 安全與禮貌 ----
    respect_robots: bool = True  # 是否遵守 robots.txt
    allow_private: bool = False  # 僅供測試：允許連到本機／內網（介面不提供此選項）

    # ---- 範圍限制（大型網站只想爬某一區塊時使用）----
    stay_in_path: bool = True  # 只爬起始網址所在路徑底下（起始網址在根目錄則不受影響）
    include: list[str] = field(default_factory=list)  # 有填時，連結必須符合其中一條才爬
    exclude: list[str] = field(default_factory=list)  # 符合任一條就不爬

    # ---- 插件選擇（以註冊表中的名稱指定）----
    fetcher: str = "requests"  # 主要抓取器名稱
    extractor: str = "bs4"  # 內容擷取器名稱
    # 動態網頁備援：主要抓取器取得的文字太少時，改用此抓取器重抓；None 代表停用
    js_fallback: str | None = "playwright"
    min_text_chars: int = 80  # 文字少於這個字數就視為「可能需要 JavaScript 渲染」


@dataclass
class FetchResult:
    """抓取器的輸出。"""

    final_url: str  # 重新導向後的最終網址
    content: bytes | str  # 網頁原始碼；bytes 讓擷取器自行偵測編碼，str 代表已解碼完成


@dataclass
class LinkInfo:
    """頁面中的一個超連結：顯示文字與已正規化的絕對網址。"""

    text: str  # 連結上看得到的文字；純圖片連結可能是替代文字或空字串
    url: str


@dataclass
class PageContent:
    """擷取器解析後的單頁內容。"""

    url: str
    title: str = ""
    text: str = ""
    links: list[str] = field(default_factory=list)  # 已正規化的絕對網址（爬蟲找子頁面用）
    link_items: list[LinkInfo] = field(default_factory=list)  # 含連結文字（給使用者看）


@dataclass
class CrawledPage:
    """成功爬取的一頁。"""

    url: str  # 最終網址（若有重新導向，是導向後的）
    depth: int  # 距離起始頁幾層（起始頁為 0）
    title: str
    text: str
    links: list[LinkInfo] = field(default_factory=list)  # 這一頁裡的所有超連結


@dataclass
class CrawlError:
    """失敗或被略過的網址與原因。"""

    url: str
    reason: str  # 人看得懂的原因，會直接顯示在介面上


@dataclass
class CrawlResult:
    """一次爬取的完整結果。"""

    pages: list[CrawledPage] = field(default_factory=list)
    errors: list[CrawlError] = field(default_factory=list)
    stopped: bool = False  # 是否被使用者中途停止
