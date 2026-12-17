"""匯出服務：列出可用的匯出格式、存檔、建議檔名。"""

from __future__ import annotations

import os
from datetime import date
from urllib.parse import urlsplit

from app.core.errors import ExportError
from app.core.interfaces import Exporter
from app.core.registry import exporters
from app.plugins import load_builtin_plugins

# 介面上的顯示順序；之後新增的格式（不在清單中）會排在最後
_PREFERRED_ORDER = ["pdf", "md", "txt"]


def available_exporters() -> dict[str, Exporter]:
    """所有已登記的匯出器，依常用順序排列。"""
    load_builtin_plugins()
    # 常用格式依 _PREFERRED_ORDER 排前面；不在清單裡的（日後新增的插件）給 99，排到最後
    names = sorted(exporters.names(), key=lambda n: _PREFERRED_ORDER.index(n) if n in _PREFERRED_ORDER else 99)
    return {name: exporters.create(name) for name in names}


def export_to_file(content: str, path: str, format_name: str) -> str:
    """用指定格式存檔，回傳實際寫入的路徑（沒有副檔名會自動補上）。失敗丟出 ExportError。"""
    load_builtin_plugins()
    exporter = exporters.create(format_name)
    if not path.lower().endswith(exporter.extension):
        path += exporter.extension
    folder = os.path.dirname(path)
    # 先確認資料夾存在，才能給出清楚的訊息，而不是各匯出器各自丟出不同的系統錯誤
    if folder and not os.path.isdir(folder):
        raise ExportError(f"資料夾不存在：{folder}")
    exporter.export(content, path)
    return path


def suggest_filename(first_url: str | None) -> str:
    """依來源網站與日期建議檔名（不含副檔名），例如 example.com_20261122。"""
    host = (urlsplit(first_url).hostname if first_url else None) or "爬取結果"
    host = host.removeprefix("www.")  # 檔名不需要 www.，更簡短
    return f"{host}_{date.today():%Y%m%d}"
