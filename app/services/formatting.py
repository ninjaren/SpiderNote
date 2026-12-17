"""把爬取結果整理成可閱讀的文字（命令列與視窗共用）。"""

from __future__ import annotations

import csv
import io
from typing import Iterable

from app.core.models import CrawledPage, LinkInfo
from app.core.url_utils import is_same_site


def format_pages(pages: Iterable[CrawledPage]) -> str:
    """把所有頁面合併成一份純文字，每頁用分隔線標示來源網址與標題。

    超連結不混進這份文字：它會被送給 LLM，網址清單只會佔用上下文、干擾整理。
    """
    blocks = []
    for p in pages:
        blocks.append(f"{'=' * 60}\n來源：{p.url}\n標題：{p.title}\n{'=' * 60}\n{p.text}\n")
    return "\n".join(blocks)


def link_scope(link: LinkInfo, page_url: str) -> str:
    """連結屬於「站內」或「站外」（以所在頁面的網站為準）。"""
    return "站內" if is_same_site(link.url, page_url) else "站外"


def format_links(pages: Iterable[CrawledPage]) -> str:
    """把所有頁面的超連結整理成文字清單，依頁面分組。"""
    blocks = []
    for p in pages:
        if not p.links:
            continue
        lines = [f"■ {p.title or p.url}\n  {p.url}"]
        for link in p.links:
            lines.append(f"  - [{link_scope(link, p.url)}] {link.text or '（無文字）'} → {link.url}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def links_to_csv(pages: Iterable[CrawledPage]) -> str:
    """所有超連結轉成 CSV（所在頁面、連結文字、連結網址、站內／站外），可用 Excel 開啟。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["所在頁面", "連結文字", "連結網址", "範圍"])
    for p in pages:
        for link in p.links:
            writer.writerow([p.url, link.text, link.url, link_scope(link, p.url)])
    return buf.getvalue()
