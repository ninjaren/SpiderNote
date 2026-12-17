"""使用者設定的儲存與讀取（JSON 檔，存在本機使用者資料夾）。

API Key 等敏感資訊只存在本機這個檔案，不會寫進程式碼或 log。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def default_settings_path() -> Path:
    """Windows 放在 %APPDATA%\\WebCrawler，其他系統放在家目錄下的 .webcrawler。"""
    base = os.environ.get("APPDATA")
    folder = Path(base) / "WebCrawler" if base else Path.home() / ".webcrawler"
    return folder / "settings.json"


@dataclass
class Settings:
    """可被記住的設定。新增欄位時給預設值即可，舊的設定檔仍能讀取。"""

    llm_provider: str = "ollama"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = ""  # 空字串代表尚未選擇，介面會自動挑第一個可用模型
    chunk_chars: int = 3500  # 長文分段的每段字數
    last_instruction: str = ""  # 上次使用的整理指令
    # 爬取的預設值（爬取頁面上仍可臨時調整）
    crawl_max_depth: int = 2
    crawl_max_pages: int = 50
    crawl_delay: float = 1.0
    crawl_js_fallback: bool = True


def _coerce(settings: Settings) -> Settings:
    """逐欄檢查型別與範圍：設定檔被手動改壞時，壞掉的欄位退回預設值，不讓程式出錯。"""
    defaults = Settings()
    for f in fields(Settings):
        value = getattr(settings, f.name)
        default = getattr(defaults, f.name)
        try:
            # 注意：bool 在 Python 是 int 的子類別，所以要先判斷 bool，
            # 並且在 int / float 判斷時明確排除 bool（True 不該被當成數字 1）
            if isinstance(default, bool):
                ok = isinstance(value, bool)
            elif isinstance(default, int):
                ok = isinstance(value, int) and not isinstance(value, bool)
            elif isinstance(default, float):
                ok = isinstance(value, (int, float)) and not isinstance(value, bool)
                value = float(value) if ok else value
            else:
                ok = isinstance(value, str)
        except (TypeError, ValueError):
            ok = False
        setattr(settings, f.name, value if ok else default)
    # 範圍限制：避免設成 0 或負數造成異常行為（請求間隔下限也保護對方網站）
    settings.chunk_chars = min(max(settings.chunk_chars, 500), 20000)
    settings.crawl_max_depth = min(max(settings.crawl_max_depth, 0), 10)
    settings.crawl_max_pages = min(max(settings.crawl_max_pages, 1), 1000)
    settings.crawl_delay = min(max(settings.crawl_delay, 0.5), 30.0)
    # 位址一定要是 http(s)，否則之後組網址會出錯（也避免被改成 file:// 之類的怪協定）
    if not settings.ollama_url.startswith(("http://", "https://")):
        settings.ollama_url = defaults.ollama_url
    return settings


class SettingsStore:
    def __init__(self, path: Path | None = None):
        self.path = path or default_settings_path()

    def load(self) -> Settings:
        """讀取設定；檔案不存在或損壞時回傳預設值，不讓程式因此無法啟動。"""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # 檔案不存在、無法讀取、或不是合法 JSON
            return Settings()
        if not isinstance(data, dict):  # 合法 JSON 但內容不是物件（例如被改成 []）
            return Settings()
        known = {f.name for f in fields(Settings)}  # 忽略未知欄位
        try:
            return _coerce(Settings(**{k: v for k, v in data.items() if k in known}))
        except TypeError:
            return Settings()

    def save(self, settings: Settings) -> None:
        """寫入設定。先寫暫存檔再取代，避免中途失敗留下半個檔案。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        # ensure_ascii=False：中文直接存成中文，方便使用者用記事本閱讀與修改
        tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)  # replace 是原子操作：要嘛完整換成新檔，要嘛維持舊檔
