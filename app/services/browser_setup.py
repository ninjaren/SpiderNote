"""動態網頁瀏覽器（Chromium）的安裝：讓沒有 Python 環境的 exe 使用者也能下載。

下載約 120MB，一定要由使用者明確操作（按鈕）才會執行，程式不會自動下載。
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Callable

from app.core.browser_env import configure_browser_path, default_browsers_path


class BrowserSetupError(Exception):
    """瀏覽器安裝失敗，訊息會顯示給使用者。"""


def install_browser(on_line: Callable[[str], None] | None = None) -> None:
    """下載 Chromium。on_line 會逐行收到安裝程式的輸出。失敗丟出 BrowserSetupError。"""
    try:
        from playwright._impl._driver import compute_driver_executable, get_driver_env
    except ImportError:
        raise BrowserSetupError("這個版本沒有包含 Playwright，無法下載瀏覽器") from None

    configure_browser_path()  # 先指定下載位置，才會裝到之後爬取時會去找的地方
    # Playwright 內附一個 Node.js 驅動程式，「install」指令就是交給它執行（等同 playwright install）
    driver = compute_driver_executable()
    # 新舊版本回傳格式不同：(node, cli.js) 或單一路徑
    command = [str(p) for p in driver] if isinstance(driver, tuple) else [str(driver)]
    env = {**get_driver_env(), **os.environ}
    env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(default_browsers_path()))

    # Windows 視窗程式啟動子程序時，避免閃出黑色主控台視窗
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.Popen(
            [*command, "install", "chromium"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
            text=True, encoding="utf-8", errors="replace", creationflags=flags,
        )
    except OSError as e:
        raise BrowserSetupError(f"無法啟動安裝程式：{e.strerror or e}") from e

    # 逐行把安裝進度回報給介面（stderr 已合併進 stdout），讀完代表子程序結束
    for line in proc.stdout:
        line = line.strip()
        if line and on_line:
            on_line(line)
    if proc.wait() != 0:
        raise BrowserSetupError("瀏覽器下載失敗，請確認網路連線後重試")
