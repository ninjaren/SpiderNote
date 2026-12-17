"""可重複使用的小元件。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class StatChip(QFrame):
    """統計小卡：上方大數字、下方說明文字。tone 可為 normal / accent / danger。"""

    # tone -> 樣式表中的 objectName；實際顏色由 theme.py 的 QSS 依 objectName 決定
    _VALUE_NAMES = {"normal": "chipValue", "accent": "chipValueAccent", "danger": "chipValueDanger"}

    def __init__(self, caption: str, tone: str = "normal", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("chip")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(0)
        self._value = QLabel("0")
        self._value.setObjectName(self._VALUE_NAMES[tone])
        caption_label = QLabel(caption)
        caption_label.setObjectName("chipCaption")
        layout.addWidget(self._value)
        layout.addWidget(caption_label)

    def set_value(self, value: int | str) -> None:
        """更新數字；整數加千分位（1,234），字串則原樣顯示。"""
        self._value.setText(f"{value:,}" if isinstance(value, int) else str(value))


class EmptyState(QWidget):
    """空狀態：尚無內容時顯示的置中提示。"""

    def __init__(self, title: str, hint: str, parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(6)
        title_label = QLabel(title)
        title_label.setObjectName("emptyTitle")
        title_label.setAlignment(Qt.AlignCenter)
        hint_label = QLabel(hint)
        hint_label.setObjectName("emptyHint")
        hint_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)
        layout.addWidget(hint_label)
