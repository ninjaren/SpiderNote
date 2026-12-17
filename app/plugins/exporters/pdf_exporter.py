"""PDF 匯出器：把 Markdown 內容渲染成 A4 的 PDF，並內嵌系統中文字型。

使用 Qt 內建的 QTextDocument（支援 Markdown）與 QPdfWriter，
不需額外安裝 PDF 套件，中文由系統字型渲染並自動內嵌到 PDF 中。
"""

from __future__ import annotations

import os

from app.core.errors import ExportError
from app.core.markdown_utils import preserve_linebreaks
from app.core.registry import exporters

# 依序嘗試的中文字型（Windows、macOS、Linux 各一）
_FONT_FAMILIES = ["Microsoft JhengHei", "PingFang TC", "Noto Sans CJK TC", "Noto Sans TC", "sans-serif"]

_gui_app = None  # 沒有視窗程式時（例如命令列），自行建立並持有 Qt 應用程式物件


@exporters.register("pdf")
class PdfExporter:
    """把 Markdown 文字轉成 PDF。注意：Qt 會把中文字轉成圖形輪廓，PDF 內的文字無法被選取複製。"""

    extension = ".pdf"
    label = "PDF 文件"

    def export(self, content: str, path: str) -> None:
        # Qt 為選配依賴；沒裝時給出明確訊息，而不是讓程式崩潰
        try:
            from PySide6.QtCore import QMarginsF
            from PySide6.QtGui import (
                QColor, QFont, QGuiApplication, QPageLayout, QPageSize, QPdfWriter,
                QTextCharFormat, QTextCursor, QTextDocument,
            )
        except ImportError:
            raise ExportError("匯出 PDF 需要 PySide6，請執行：pip install PySide6") from None

        global _gui_app
        if QGuiApplication.instance() is None:
            # 無視窗環境下，用離屏模式建立，只為了讓字型系統可用
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            _gui_app = QGuiApplication([])

        # 先確認目標路徑可寫入：QPdfWriter 開檔失敗時不會丟例外
        try:
            open(path, "wb").close()
        except OSError as e:
            raise ExportError(f"無法寫入檔案：{e.strerror or e}") from e

        # 用 QTextDocument 當「排版引擎」：它能解析 Markdown，也能分頁輸出到 PDF
        doc = QTextDocument()
        font = QFont()
        font.setFamilies(_FONT_FAMILIES)  # 依序找到第一個系統有的字型，確保中文能顯示
        font.setPointSizeF(11)
        doc.setDefaultFont(font)
        doc.setMarkdown(preserve_linebreaks(content))

        # 一律用黑色文字：程式介面是深色主題，預設文字色是淺色，直接印出來會變成白底白字
        cursor = QTextCursor(doc)
        cursor.select(QTextCursor.Document)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("black"))
        cursor.mergeCharFormat(fmt)

        writer = QPdfWriter(path)
        writer.setPageSize(QPageSize(QPageSize.A4))
        writer.setPageMargins(QMarginsF(20, 20, 20, 20), QPageLayout.Millimeter)  # 四邊各留 20mm
        writer.setTitle(os.path.splitext(os.path.basename(path))[0])
        try:
            doc.print_(writer)
        except Exception as e:
            raise ExportError(f"產生 PDF 失敗：{type(e).__name__}") from e
