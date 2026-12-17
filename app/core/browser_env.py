"""Playwright 瀏覽器的存放位置設定。

打包成 exe 後，Playwright 預設會去 exe 解壓縮的暫存資料夾找瀏覽器，那裡當然沒有。
所以在打包環境下，明確指定使用「使用者層級的共用位置」（與 playwright install 的預設位置相同），
這樣不論是用指令安裝，還是由程式內的按鈕下載，都會放在同一處、也能被找到。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def default_browsers_path() -> Path:
    """Playwright 慣用的瀏覽器下載位置（各作業系統不同）。"""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def is_frozen() -> bool:
    """是否為 PyInstaller 打包後的執行環境（打包後 sys 會多一個 frozen 屬性）。"""
    return bool(getattr(sys, "frozen", False))


def configure_browser_path() -> None:
    """打包環境下，若使用者沒有自行指定，就把瀏覽器位置設為共用位置。

    必須在啟動 Playwright 之前呼叫，因為 Playwright 啟動時就會讀取這個環境變數。
    """
    if not is_frozen():
        return  # 開發環境用 Playwright 預設行為即可
    current = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    # 沒設定，或設成 "0"（代表放在套件資料夾內，打包後不適用）→ 改用共用位置
    if not current or current == "0":
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(default_browsers_path())
