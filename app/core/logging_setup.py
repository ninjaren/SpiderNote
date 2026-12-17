"""記錄檔：把未預期的錯誤寫到本機檔案，方便事後排查。

記錄只含錯誤的堆疊資訊，不記錄網頁內容、LLM 內容或任何金鑰。
"""

from __future__ import annotations

import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from .settings import default_settings_path

LOGGER_NAME = "webcrawler"


def log_path() -> Path:
    """記錄檔位置：與設定檔放在同一個資料夾（%APPDATA%\\WebCrawler\\app.log）。"""
    return default_settings_path().with_name("app.log")


def setup_logging() -> logging.Logger:
    """建立記錄器（最多保留 3 個、各 500KB 的檔案）。檔案無法建立時改為只輸出到標準錯誤。"""
    logger = logging.getLogger(LOGGER_NAME)
    if logger.handlers:
        return logger  # 已經設定過就直接沿用，避免重複加 handler 造成每行記錄重複寫入
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(path, maxBytes=500_000, backupCount=2, encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    return logger


def install_excepthooks(on_error: Callable[[str], None] | None = None) -> None:
    """安裝全域例外處理：所有沒被接住的例外都寫進記錄檔，並（可選）通知使用者。

    on_error 會收到一段人看得懂的訊息，例如用來顯示對話框。
    """
    logger = setup_logging()

    def report(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            return  # Ctrl+C 是使用者主動中斷，不算錯誤
        logger.error("未處理的例外", exc_info=(exc_type, exc, tb))
        if on_error:
            on_error(f"{exc_type.__name__}: {exc}")

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        # 背景執行緒的例外不會走 sys.excepthook，要另外掛 threading.excepthook
        report(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = report  # 主執行緒（含 Qt 事件處理中）的未處理例外
    threading.excepthook = thread_hook
