"""主視窗外殼：左側步驟列 + 右側頁面。

流程為三個步驟（爬取 → LLM 整理 → 編輯與匯出）。
步驟 2、3 在爬取完成、有文字可用後才會啟用。
新增步驟只要實作一個頁面 widget，再加到 _STEPS 清單即可，不必改動視窗其他部分。

本層只呼叫 services 與 core 的公開介面，不直接使用任何具體插件。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.models import CrawlResult
from app.core.settings import SettingsStore
from app.plugins import load_builtin_plugins, load_errors
from app.services.export import export_to_file
from app.services.formatting import format_pages

from .pages.crawl_page import CrawlerFactory, CrawlPage, default_crawler_factory
from .pages.export_page import ExportFunc, ExportPage, SavePathPicker, default_save_picker
from .pages.polish_page import PolishPage, ProviderFactory, default_provider_factory
from .settings_dialog import SettingsDialog

# 側邊欄標籤：(已啟用時, 尚未啟用時)
_LABELS = [
    ("①  爬取網頁", "①  爬取網頁"),
    ("②  LLM 整理", "②  LLM 整理　先爬取"),
    ("③  編輯與匯出", "③  編輯與匯出　先爬取"),
]


class MainWindow(QMainWindow):
    """主視窗：組合三個頁面與側邊欄，負責頁面之間的資料傳遞。

    各個「工廠／函式」參數（crawler_factory 等）預設使用真實實作；
    自動化測試時可換成假的版本，不必真的上網或呼叫 LLM。
    """

    def __init__(
        self,
        crawler_factory: CrawlerFactory = default_crawler_factory,
        provider_factory: ProviderFactory = default_provider_factory,
        settings_store: SettingsStore | None = None,
        export_func: ExportFunc = export_to_file,
        save_picker: SavePathPicker = default_save_picker,
    ):
        super().__init__()
        self.setWindowTitle("網頁文字爬蟲")
        self.resize(1180, 780)
        self.setMinimumSize(980, 640)

        # 設定存取物件由主視窗統一建立，再分送給需要的頁面，大家讀寫同一份設定檔
        self._store = settings_store or SettingsStore()
        self.crawl_page = CrawlPage(crawler_factory, self._store)
        self.polish_page = PolishPage(self._store, provider_factory)
        self.export_page = ExportPage(export_func, save_picker)
        # QStackedWidget 一次只顯示其中一頁；加入順序要與 _LABELS（側邊欄）一致
        self._stack = QStackedWidget()
        self._stack.addWidget(self.crawl_page)
        self._stack.addWidget(self.polish_page)
        self._stack.addWidget(self.export_page)

        root = QWidget()
        root.setObjectName("content")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())
        layout.addWidget(self._stack, 1)
        self.setCentralWidget(root)

        # 爬取完成且有文字 → 交給整理頁並啟用步驟 2
        self.crawl_page.crawled.connect(self._on_crawled)
        # 整理完成 → 結果交給編輯頁；整理頁的「前往」按鈕 → 切到步驟 3
        self.polish_page.polished.connect(self._on_polished)
        self.polish_page.request_edit.connect(lambda: self._go_to_step(2))

        # 啟動時檢查插件載入狀況，有問題就明確告知
        load_builtin_plugins()
        for module, message in load_errors:
            self.crawl_page.log_view.appendPlainText(f"[插件載入失敗] {module}：{message}")

    def _build_sidebar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("sidebar")
        bar.setFixedWidth(230)
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 26, 0, 18)
        layout.setSpacing(0)

        title = QLabel("網頁文字爬蟲")
        title.setObjectName("appTitle")
        subtitle = QLabel("爬取 · 整理 · 匯出")
        subtitle.setObjectName("appSubtitle")
        title.setContentsMargins(20, 0, 20, 0)
        subtitle.setContentsMargins(20, 2, 20, 22)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # 步驟按鈕：互斥選取，尚不能用的步驟停用
        group = QButtonGroup(self)
        group.setExclusive(True)
        self._step_buttons: list[QPushButton] = []
        for index, (_, off_label) in enumerate(_LABELS):
            btn = QPushButton(off_label)
            btn.setObjectName("step")
            btn.setCheckable(True)
            btn.setEnabled(index == 0)  # 只有第一步一開始可用
            btn.setChecked(index == 0)
            # i=index 把「目前這一輪的 index」綁進 lambda；不這樣寫，所有按鈕都會跳到最後一步
            btn.clicked.connect(lambda _=False, i=index: self._go_to_step(i))
            group.addButton(btn)
            layout.addWidget(btn)
            self._step_buttons.append(btn)

        layout.addStretch(1)
        settings_btn = QPushButton("⚙  設定")
        settings_btn.setObjectName("sidebarButton")
        settings_btn.setCursor(Qt.PointingHandCursor)
        settings_btn.clicked.connect(self.open_settings)
        layout.addWidget(settings_btn)
        layout.addSpacing(10)
        footer = QLabel("僅限個人研究使用\n請遵守網站服務條款")
        footer.setObjectName("sidebarFooter")
        footer.setContentsMargins(20, 0, 20, 0)
        layout.addWidget(footer)
        return bar

    def open_settings(self) -> None:
        """開啟設定對話框；儲存後讓各頁重新讀取設定。"""
        if SettingsDialog(self._store, self).exec() == QDialog.Accepted:
            self.crawl_page.reload_settings()
            self.polish_page.reload_settings()

    def _go_to_step(self, index: int) -> None:
        """切換到指定步驟，並同步側邊欄的選取狀態。"""
        self._stack.setCurrentIndex(index)
        self._step_buttons[index].setChecked(True)

    def _enable_step(self, index: int) -> None:
        """啟用某個步驟按鈕，並把「先爬取」的提示文字換回正常標籤。"""
        button = self._step_buttons[index]
        button.setText(_LABELS[index][0])
        button.setEnabled(True)

    def _on_crawled(self, result: CrawlResult) -> None:
        """爬取完成：有頁面就把文字交給整理頁與編輯頁，並啟用步驟 2、3。"""
        if not result.pages:
            return
        self.polish_page.set_source(result)
        self.export_page.set_first_url(result.pages[0].url)
        # 先放入原始文字，讓使用者不經過 LLM 也能直接編輯匯出；整理完成後會被整理結果取代
        self.export_page.load_text(format_pages(result.pages))
        self._enable_step(1)
        self._enable_step(2)

    def _on_polished(self, text: str) -> None:
        """整理完成：把結果載入編輯頁（使用者若已手動改過內容會先詢問）。"""
        self.export_page.load_text(text)

    def closeEvent(self, event) -> None:
        """關閉視窗：先讓背景執行緒（爬取、LLM）安全停下，避免程式殘留在背景。"""
        self.crawl_page.shutdown()
        self.polish_page.shutdown()
        super().closeEvent(event)
