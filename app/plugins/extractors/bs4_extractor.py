"""BeautifulSoup 擷取器：從網頁原始碼取出標題、純文字與子連結。"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from app.core.models import LinkInfo, PageContent
from app.core.registry import extractors
from app.core.url_utils import normalize_url

# 這些標籤的內容不是正文，直接移除
_NOISE_TAGS = [
    "script", "style", "noscript", "template", "svg", "canvas", "iframe",
    "form", "nav", "footer", "header", "aside", "button", "select",
]

# 區塊級標籤：前後插入換行，讓文字保留段落結構
_BLOCK_TAGS = [
    "p", "div", "section", "article", "main", "li", "ul", "ol", "tr", "table",
    "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "br", "hr", "dd", "dt",
]


def _clean_text(raw: str) -> str:
    """整理空白：行內多餘空白壓成一個、連續空行縮減。"""
    lines = []
    for line in raw.splitlines():
        # 　 為全形空白、\xa0 為不斷行空白
        lines.append(re.sub(r"[ \t　\xa0]+", " ", line).strip())
    text = "\n".join(lines)
    # 連續三個以上換行縮成兩個（保留段落間距）
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _link_text(a) -> str:
    """連結顯示文字；純圖片連結改用 alt / title / aria-label 代替。"""
    text = re.sub(r"\s+", " ", a.get_text(" ")).strip()
    if text:
        return text
    img = a.find("img")
    for candidate in (img.get("alt") if img else None, a.get("title"), a.get("aria-label")):
        if candidate and candidate.strip():
            return candidate.strip()
    return ""


@extractors.register("bs4")
class Bs4Extractor:
    """通用擷取器。content 建議傳 bytes，BeautifulSoup 會自動偵測編碼，減少中文亂碼。"""

    def extract(self, content: bytes | str, url: str) -> PageContent:
        # lxml 解析器比內建的 html.parser 快，也較能容忍破碎的 HTML
        soup = BeautifulSoup(content, "lxml")

        # 1. 先收集連結：導覽列的連結對「找子頁面」很重要，所以要在移除雜訊之前做
        #    links 給爬蟲找子頁面用（只有網址）；link_items 給使用者看（含連結文字）
        links: list[str] = []
        link_items: list[LinkInfo] = []
        index: dict[str, int] = {}  # 網址 -> link_items 的位置，同網址只留一筆
        for a in soup.find_all("a", href=True):
            link = normalize_url(a["href"], base=url)
            if not link:
                continue
            text = _link_text(a)
            if link in index:
                # 同一網址先前沒有文字（例如圖片連結），後面出現的文字補上去
                if text and not link_items[index[link]].text:
                    link_items[index[link]].text = text
                continue
            index[link] = len(link_items)
            links.append(link)
            link_items.append(LinkInfo(text, link))

        # 2. 標題
        title = soup.title.get_text(strip=True) if soup.title else ""

        # 3. 移除雜訊標籤
        for tag in soup(_NOISE_TAGS):
            tag.decompose()

        # 4. 優先使用 <main> 或 <article> 當正文範圍，沒有就用整個 <body>
        root = soup.find("main") or soup.find("article") or soup.body or soup

        # 5. 在區塊標籤前後補換行，之後 get_text 才不會把整頁黏成一行
        for tag in root.find_all(_BLOCK_TAGS):
            tag.insert_before("\n")
            tag.insert_after("\n")

        text = _clean_text(root.get_text(separator=""))
        return PageContent(url=url, title=title, text=text, links=links, link_items=link_items)
