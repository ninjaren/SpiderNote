"""Markdown 匯出器：存成 UTF-8 的 .md 檔，內容原樣輸出。"""

from __future__ import annotations

from app.core.errors import ExportError
from app.core.registry import exporters


@exporters.register("md")
class MarkdownExporter:
    """內容原樣寫成 .md（編輯區的文字本來就是 Markdown，不需轉換）。"""

    extension = ".md"
    label = "Markdown"

    def export(self, content: str, path: str) -> None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError as e:
            raise ExportError(f"無法寫入檔案：{e.strerror or e}") from e
