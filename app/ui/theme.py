"""視覺主題：統一的顏色、字型與 Qt 樣式表（QSS）。

所有外觀都集中在這裡，想換配色只要改下面的色票。
設計風格：柔和深色（深灰藍，不是純黑），單一淡紫藍主色。
層次由淺到深：側邊欄（最深）→ 內容區底色 → 卡片（最亮）。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QWidget

# ---- 色票 ----
SIDEBAR = "#1B1E27"  # 側邊欄底色（最深）
BG = "#222632"  # 內容區底色
CARD = "#2B303E"  # 卡片底色（最亮）
BORDER = "#3A4054"  # 邊框、分隔線
BORDER_STRONG = "#4A5068"  # 輸入框邊框
HOVER = "#343A4C"  # 滑過、數字框按鈕底色
TEXT = "#E6E8F2"  # 主要文字
MUTED = "#8F96AD"  # 次要文字
DISABLED = "#5A6178"  # 停用文字

ACCENT = "#8B93FF"  # 主色（淡紫藍）
ACCENT_HOVER = "#A3A9FF"  # 主色（滑過）
ACCENT_PRESSED = "#7880F0"  # 主色（按下）
ACCENT_SOFT = "#363C5E"  # 主色淡底（選取列）
ON_ACCENT = "#14162A"  # 主色按鈕上的文字（深色，對比才夠）
DANGER = "#F28B8B"  # 停止／失敗

FONT_FAMILY = "Microsoft JhengHei UI"  # Windows 的繁中介面字型，缺少時 Qt 會自動遞補


def add_shadow(widget: QWidget, blur: int = 28, dy: int = 6, alpha: int = 70) -> None:
    """幫卡片加上柔和陰影。深色背景需要較深的陰影才看得出來。"""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    effect.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(effect)


def apply_theme(app: QApplication) -> None:
    """套用字型、調色盤與樣式表到整個應用程式。"""
    app.setStyle("Fusion")  # Fusion 風格對樣式表支援最完整，各平台外觀一致
    # 明確指定調色盤：不論系統是淺色或深色模式，外觀都一致
    # （未自訂樣式的元件，例如數字框，會依這份調色盤上色）
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(BG))
    palette.setColor(QPalette.WindowText, QColor(TEXT))
    palette.setColor(QPalette.Base, QColor(CARD))
    palette.setColor(QPalette.AlternateBase, QColor(HOVER))
    palette.setColor(QPalette.Text, QColor(TEXT))
    palette.setColor(QPalette.PlaceholderText, QColor(MUTED))
    palette.setColor(QPalette.Button, QColor(HOVER))
    palette.setColor(QPalette.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ToolTipBase, QColor(SIDEBAR))
    palette.setColor(QPalette.ToolTipText, QColor(TEXT))
    palette.setColor(QPalette.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.HighlightedText, QColor(ON_ACCENT))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(DISABLED))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(DISABLED))
    palette.setColor(QPalette.Disabled, QPalette.WindowText, QColor(DISABLED))
    app.setPalette(palette)
    app.setFont(QFont(FONT_FAMILY, 10))
    app.setStyleSheet(STYLESHEET)


# 樣式表（QSS，語法類似 CSS）。
# - 以 objectName 為選擇器（QLabel#pageTitle 對應程式中 setObjectName("pageTitle")）
# - 用 f-string 帶入上方色票，所以大括號要寫成雙層 {{ }}
# - 數字框、核取方塊刻意不自訂：自訂後箭頭與勾選記號容易消失
STYLESHEET = f"""
* {{ font-family: "{FONT_FAMILY}", "Segoe UI", sans-serif; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#content, QWidget#page {{ background: {BG}; }}
QPushButton#sidebarButton {{
    color: {MUTED}; background: transparent; text-align: left; border: none;
    padding: 10px 20px; font-size: 13px;
}}
QPushButton#sidebarButton:hover {{ color: {TEXT}; background: rgba(255,255,255,0.05); }}
QToolTip {{ background: {SIDEBAR}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px 8px; }}

/* ---------- 側邊欄 ---------- */
QFrame#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QLabel#appTitle {{ font-size: 17px; font-weight: 700; }}
QLabel#appSubtitle {{ color: {MUTED}; font-size: 12px; }}
QLabel#sidebarFooter {{ color: {DISABLED}; font-size: 11px; }}
QPushButton#step {{
    color: {MUTED}; background: transparent; text-align: left;
    padding: 12px 16px; border: none; border-left: 3px solid transparent;
    border-radius: 0; font-size: 14px;
}}
QPushButton#step:hover:!disabled {{ background: rgba(255,255,255,0.05); color: {TEXT}; }}
QPushButton#step:checked {{
    background: {ACCENT_SOFT}; color: {TEXT};
    border-left: 3px solid {ACCENT}; font-weight: 700;
}}
QPushButton#step:disabled {{ color: {DISABLED}; }}

/* ---------- 卡片 ---------- */
QFrame#card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 14px; }}
QLabel#pageTitle {{ font-size: 22px; font-weight: 700; }}
QLabel#pageHint {{ color: {MUTED}; font-size: 13px; }}
QLabel#fieldLabel {{ color: {MUTED}; font-size: 12px; }}
QLabel#status {{ color: {MUTED}; font-size: 13px; }}
QLabel#previewTitle {{ font-size: 15px; font-weight: 700; }}
QLabel#previewUrl {{ color: {MUTED}; font-size: 12px; }}
QLabel#emptyTitle {{ font-size: 16px; font-weight: 700; }}
QLabel#emptyHint {{ color: {MUTED}; font-size: 13px; }}

/* ---------- 統計小卡 ---------- */
QFrame#chip {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 12px; }}
QLabel#chipValue {{ font-size: 24px; font-weight: 700; }}
QLabel#chipValueAccent {{ font-size: 24px; font-weight: 700; color: {ACCENT}; }}
QLabel#chipValueDanger {{ font-size: 24px; font-weight: 700; color: {DANGER}; }}
QLabel#chipCaption {{ color: {MUTED}; font-size: 12px; }}

/* ---------- 輸入元件 ---------- */
QLineEdit#urlEdit {{
    background: {BG}; border: 1.5px solid {BORDER_STRONG}; border-radius: 12px;
    padding: 0 16px; font-size: 15px; min-height: 48px;
    selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
}}
QLineEdit#urlEdit:focus {{ border: 1.5px solid {ACCENT}; }}
QLineEdit#urlEdit:disabled {{ color: {MUTED}; }}
/* 數字框與核取方塊刻意不自訂外觀：沿用 Fusion 原生樣式，箭頭與勾選記號才會正確顯示 */
QSpinBox, QDoubleSpinBox {{ min-width: 80px; min-height: 28px; }}
QCheckBox {{ spacing: 8px; }}

/* ---------- 按鈕 ---------- */
QPushButton#primary {{
    background: {ACCENT}; color: {ON_ACCENT}; border: none; border-radius: 12px;
    padding: 0 26px; min-height: 48px; font-size: 15px; font-weight: 700;
}}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#primary:disabled {{ background: {HOVER}; color: {DISABLED}; }}
QPushButton#danger {{
    background: transparent; color: {DANGER}; border: 1.5px solid {DANGER}; border-radius: 12px;
    padding: 0 22px; min-height: 48px; font-size: 15px; font-weight: 700;
}}
QPushButton#danger:hover {{ background: rgba(242,139,139,0.12); }}
QPushButton#danger:disabled {{ color: {DISABLED}; border-color: {BORDER}; }}
QToolButton#linkButton {{
    border: none; background: transparent; color: {ACCENT};
    font-size: 13px; font-weight: 600; padding: 4px 2px;
}}
QToolButton#linkButton:hover {{ color: {ACCENT_HOVER}; }}

QPushButton#secondary {{
    background: transparent; color: {TEXT}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
    padding: 6px 14px; min-height: 22px;
}}
QPushButton#secondary:hover {{ background: {HOVER}; }}
QPushButton#secondary:disabled {{ color: {DISABLED}; border-color: {BORDER}; }}
QPlainTextEdit#textBox, QLineEdit#fieldEdit {{
    background: {BG}; border: 1px solid {BORDER_STRONG}; border-radius: 10px; padding: 8px 12px;
    selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
}}
QPlainTextEdit#textBox:focus, QLineEdit#fieldEdit:focus {{ border: 1px solid {ACCENT}; }}
QLabel#okText {{ color: #7FD6A4; font-size: 12px; }}
QLabel#warnText {{ color: {DANGER}; font-size: 12px; }}

/* ---------- 進度條 ---------- */
QProgressBar {{ background: {BORDER}; border: none; border-radius: 2px; max-height: 4px; min-height: 4px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}

/* ---------- 分頁 ---------- */
QTabWidget::pane {{ border: none; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 9px 18px; margin-right: 4px;
    border: none; border-bottom: 2px solid transparent; font-size: 14px;
}}
QTabBar::tab:hover {{ color: {TEXT}; }}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; font-weight: 700; }}

/* ---------- 表格與文字區 ---------- */
QTableWidget {{
    background: {CARD}; border: none; outline: none; gridline-color: transparent;
    selection-background-color: {ACCENT_SOFT}; selection-color: {TEXT};
}}
QTableWidget::item {{ padding: 6px 10px; border-bottom: 1px solid {BORDER}; }}
QHeaderView::section {{
    background: {CARD}; color: {MUTED}; border: none; border-bottom: 1px solid {BORDER};
    padding: 8px 10px; font-size: 12px; font-weight: 600;
}}
QPlainTextEdit#preview, QTextBrowser#preview {{
    background: {CARD}; border: none; padding: 6px 14px; font-size: 14px;
    selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};
}}
QPlainTextEdit#logView {{
    background: {SIDEBAR}; color: {MUTED}; border: none; border-radius: 10px;
    padding: 10px 14px; font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px;
}}
QSplitter::handle {{ background: {BORDER}; width: 1px; }}

/* ---------- 捲軸 ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER_STRONG}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {MUTED}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; border-radius: 4px; min-width: 30px; }}
"""
