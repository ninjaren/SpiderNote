"""步驟 3：編輯與匯出。

使用者在這裡做最後修改（可切到預覽看排版），再選擇 PDF / Markdown / 純文字存檔。
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QStandardPaths, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.errors import ExportError
from app.core.markdown_utils import preserve_linebreaks
from app.services.export import available_exporters, export_to_file, suggest_filename

from ..theme import add_shadow
from ..widgets import StatChip

# 存檔函式：(內容, 路徑, 格式名稱) -> 實際路徑。測試時可換掉
ExportFunc = Callable[[str, str, str], str]
# 選擇存檔位置的函式：(視窗, 預設路徑, 篩選字串) -> 路徑（空字串代表取消）。測試時可換掉
SavePathPicker = Callable[[QWidget, str, str], str]


def default_save_picker(parent: QWidget, default_path: str, filters: str) -> str:
    """預設的存檔位置選擇器：跳出系統的「另存新檔」對話框。取消時回傳空字串。"""
    path, _ = QFileDialog.getSaveFileName(parent, "儲存檔案", default_path, filters)
    return path


class ExportPage(QWidget):
    """步驟 3 的頁面：編輯文字、預覽排版，並匯出成各種格式。

    存檔函式與路徑選擇器都可由外部注入，測試時就不必真的跳出對話框或寫檔。
    """

    def __init__(self, export_func: ExportFunc = export_to_file, save_picker: SavePathPicker = default_save_picker):
        super().__init__()
        self.setObjectName("page")
        self._export_func = export_func
        self._save_picker = save_picker
        self._exporters = available_exporters()  # 格式名稱 -> 匯出器
        self._first_url: str | None = None  # 用來建議檔名
        # 下次存檔對話框預設開啟的資料夾：一開始是「文件」，存過檔後記住上次的位置
        self._last_folder = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        self._last_saved_path = ""  # 最後一次成功存檔的完整路徑；空字串代表尚未存過
        self._build_ui()

    # ------------------------------------------------------------------
    # 建立介面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(16)

        title = QLabel("編輯與匯出")
        title.setObjectName("pageTitle")
        hint = QLabel("在這裡做最後修改，確認後選擇格式存檔。內容以 Markdown 語法排版（# 標題、- 清單、**粗體**）。")
        hint.setObjectName("pageHint")
        root.addWidget(title)
        root.addWidget(hint)

        root.addWidget(self._build_export_card())

        stats = QHBoxLayout()
        stats.setSpacing(12)
        self.chip_chars = StatChip("字數", "accent")
        self.chip_lines = StatChip("行數")
        stats.addWidget(self.chip_chars, 1)
        stats.addWidget(self.chip_lines, 1)
        root.addLayout(stats)

        root.addWidget(self._build_editor_card(), 1)

    def _build_export_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(10)
        label = QLabel("匯出格式")
        label.setObjectName("fieldLabel")
        self.format_combo = QComboBox()
        # 選單項目由已登記的匯出器自動產生；新增匯出插件後，這裡不必改就會多一個選項。
        # 顯示文字是人看的，itemData 存插件名稱（程式用來查找匯出器）
        for name, exporter in self._exporters.items():
            self.format_combo.addItem(f"{exporter.label}（{exporter.extension}）", name)
        self.export_btn = QPushButton("⤓  匯出檔案")
        self.export_btn.setObjectName("primary")
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.setEnabled(False)  # 有內容才可匯出
        self.export_btn.clicked.connect(self.export_file)
        self.open_folder_btn = QPushButton("開啟所在資料夾")
        self.open_folder_btn.setObjectName("secondary")
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_folder)
        row.addWidget(label)
        row.addWidget(self.format_combo)
        row.addStretch(1)
        row.addWidget(self.open_folder_btn)
        row.addWidget(self.export_btn)
        layout.addLayout(row)

        self.status_label = QLabel("尚無內容可匯出")
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        return card

    def _build_editor_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(6, 6, 6, 6)

        self.tabs = QTabWidget()
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("preview")
        self.editor.setPlaceholderText("整理後的內容會出現在這裡，可以直接修改。")
        self.editor.textChanged.connect(self._on_text_changed)
        self.preview = QTextBrowser()
        self.preview.setObjectName("preview")
        self.preview.setOpenExternalLinks(True)
        self.tabs.addTab(self.editor, "編輯")
        self.tabs.addTab(self.preview, "預覽")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        layout.addWidget(self.tabs)
        return card

    # ------------------------------------------------------------------
    # 內容
    # ------------------------------------------------------------------
    def set_first_url(self, url: str | None) -> None:
        """記下來源網址，用來建議預設檔名。"""
        self._first_url = url

    def has_unsaved_edits(self) -> bool:
        """使用者是否在這個編輯區手動改過內容。"""
        return self.editor.document().isModified()

    def load_text(self, text: str, ask_if_edited: bool = True) -> bool:
        """載入新內容到編輯區。使用者改過內容時先詢問，回傳是否真的載入。"""
        if ask_if_edited and self.has_unsaved_edits() and self.editor.toPlainText().strip():
            answer = QMessageBox.question(
                self, "取代編輯中的內容？", "編輯區有你修改過的內容，載入新內容會取代它。要繼續嗎？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return False
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)  # 程式載入的內容不算「使用者改過」
        self.tabs.setCurrentIndex(0)
        return True

    def current_text(self) -> str:
        """編輯區目前的內容（含使用者的修改）。"""
        return self.editor.toPlainText()

    def _on_text_changed(self) -> None:
        """內容變動：更新字數、行數，並決定匯出按鈕是否可用。"""
        text = self.editor.toPlainText()
        self.chip_chars.set_value(len(text))
        self.chip_lines.set_value(len(text.splitlines()))
        has_text = bool(text.strip())
        self.export_btn.setEnabled(has_text)
        if not self._last_saved_path:  # 還沒存過檔時才更新提示，避免蓋掉「已儲存」訊息
            self.status_label.setText("可以匯出了" if has_text else "尚無內容可匯出")

    def _on_tab_changed(self, index: int) -> None:
        if index == 1:  # 切到預覽時才渲染，避免每打一個字都重算
            self.preview.setMarkdown(preserve_linebreaks(self.editor.toPlainText()))

    # ------------------------------------------------------------------
    # 匯出
    # ------------------------------------------------------------------
    def export_file(self) -> None:
        """匯出流程：選格式 → 選存檔位置 → 呼叫匯出函式 → 回報結果。"""
        text = self.editor.toPlainText()
        if not text.strip():
            self.status_label.setText("沒有內容可匯出")
            return

        format_name = self.format_combo.currentData()
        exporter = self._exporters[format_name]
        default_path = f"{self._last_folder}/{suggest_filename(self._first_url)}{exporter.extension}"
        filters = f"{exporter.label} (*{exporter.extension})"
        path = self._save_picker(self, default_path, filters)
        if not path:
            return  # 使用者取消

        try:
            saved = self._export_func(text, path, format_name)
        except ExportError as e:
            self.status_label.setText(f"匯出失敗：{e}")
            QMessageBox.warning(self, "匯出失敗", str(e))
            return
        except Exception as e:  # 外掛的未預期錯誤也要顯示，不能讓程式崩潰
            self.status_label.setText(f"匯出失敗：{type(e).__name__}")
            QMessageBox.warning(self, "匯出失敗", f"{type(e).__name__}: {e}")
            return

        self._last_saved_path = saved
        self._last_folder = str(Path(saved).parent)
        self.status_label.setText(f"已儲存：{saved}")
        self.open_folder_btn.setVisible(True)

    def _open_folder(self) -> None:
        """用系統檔案總管開啟最後一次存檔所在的資料夾。"""
        if self._last_saved_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._last_folder))

