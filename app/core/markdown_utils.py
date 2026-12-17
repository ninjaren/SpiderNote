"""Markdown 相關的小工具（預覽與 PDF 匯出共用）。"""

from __future__ import annotations

import re


def preserve_linebreaks(text: str) -> str:
    """讓單一換行在 Markdown 渲染時也保留。

    標準 Markdown 會把「單一換行」併成同一段落，但爬取的純文字、使用者在編輯區按的 Enter，
    都期望換行就是換行。做法是在單一換行前補兩個空白（Markdown 的強制換行語法）。
    空行（段落分隔）維持不變。
    """
    # (?<!\n)\n(?!\n)：前後都不是換行的「孤立換行」；兩個以上連續換行（段落分隔）不會被碰到
    return re.sub(r"(?<!\n)\n(?!\n)", "  \n", text)
