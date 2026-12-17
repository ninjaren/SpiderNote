"""TXT 匯出器：存成 UTF-8 純文字檔。內容原樣輸出，不處理 Markdown 語法。"""

from __future__ import annotations

from app.core.errors import ExportError
from app.core.registry import exporters


@exporters.register("txt")
class TxtExporter:
    """純文字匯出；一律用 UTF-8 編碼，避免中文在不同系統開啟時亂碼。"""

    extension = ".txt"
    label = "純文字"

    def export(self, content: str, path: str) -> None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError as e:
            raise ExportError(f"無法寫入檔案：{e.strerror or e}") from e
