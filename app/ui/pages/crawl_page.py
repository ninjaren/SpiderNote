"""步驟 1：爬取網頁。

版面：標題 → 網址卡片（輸入框 + 開始/停止 + 可收合設定）→ 統計小卡 →
      結果卡片（左：頁面清單，右：文字預覽；另有進度記錄分頁）。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.core.models import CrawlConfig, CrawledPage, CrawlError, CrawlResult
from app.core.settings import Settings, SettingsStore
from app.services.crawler import Crawler
from app.services.formatting import link_scope, links_to_csv

from ..crawl_thread import CrawlThread
from ..theme import add_shadow
from ..widgets import EmptyState, StatChip

# 建立爬蟲的工廠函式：(設定, 各種回呼) -> 爬蟲。測試時可換成使用假抓取器的版本
CrawlerFactory = Callable[..., Crawler]


def default_crawler_factory(config: CrawlConfig, **callbacks) -> Crawler:
    """預設的爬蟲工廠：建立真正會上網的爬蟲。callbacks 是進度／頁面／錯誤回呼。"""
    return Crawler(config, **callbacks)


class CrawlPage(QWidget):
    """步驟 1 的頁面：輸入網址與設定，背景爬取，即時列出結果。

    資料流：使用者按開始 → CrawlThread（背景）→ 以訊號回報 → 本頁更新畫面 →
    完成後發出 crawled 訊號，由主視窗把結果交給後面的步驟。
    """

    crawled = Signal(object)  # 爬取完成，帶出 CrawlResult（供後續步驟使用）

    def __init__(self, crawler_factory: CrawlerFactory = default_crawler_factory,
                 settings_store: SettingsStore | None = None):
        super().__init__()
        self._store = settings_store
        self.setObjectName("page")
        self._crawler_factory = crawler_factory
        self._thread: CrawlThread | None = None  # 目前的背景執行緒；None 代表沒有在爬取
        self._pages: list[CrawledPage] = []  # 與表格列一一對應（第 N 列就是 _pages[N]）
        self._error_count = 0  # 失敗／略過的頁數，顯示在統計小卡
        self.last_result: CrawlResult | None = None
        self._build_ui()
        self.reload_settings()

    # ------------------------------------------------------------------
    # 建立介面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(16)

        title = QLabel("爬取網頁")
        title.setObjectName("pageTitle")
        hint = QLabel("貼上網址，程式會自動爬取該網站（含子頁面）的文字內容。")
        hint.setObjectName("pageHint")
        root.addWidget(title)
        root.addWidget(hint)

        root.addWidget(self._build_input_card())
        root.addLayout(self._build_stats())
        root.addWidget(self._build_results_card(), 1)

    def _build_input_card(self) -> QFrame:
        """上方的輸入卡片：網址列、開始／停止、進度條、可收合的設定。"""
        card = QFrame()
        card.setObjectName("card")
        add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 14)
        layout.setSpacing(10)

        # 網址列
        row = QHBoxLayout()
        row.setSpacing(10)
        self.url_edit = QLineEdit()
        self.url_edit.setObjectName("urlEdit")
        self.url_edit.setPlaceholderText("貼上要爬取的網址，例如 https://example.com")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.returnPressed.connect(self.start_crawl)  # 按 Enter 也能開始
        self.start_btn = QPushButton("▶  開始爬取")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.clicked.connect(self.start_crawl)
        self.stop_btn = QPushButton("■  停止")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_crawl)
        row.addWidget(self.url_edit, 1)
        row.addWidget(self.start_btn)
        row.addWidget(self.stop_btn)
        layout.addLayout(row)

        # 進度條與狀態文字
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        status_row = QHBoxLayout()
        self.status_label = QLabel("就緒")
        self.status_label.setObjectName("status")
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.settings_toggle = QToolButton()
        self.settings_toggle.setObjectName("linkButton")
        self.settings_toggle.setText("⚙ 爬取設定  ▾")
        self.settings_toggle.setCheckable(True)
        self.settings_toggle.setCursor(Qt.PointingHandCursor)
        self.settings_toggle.toggled.connect(self._toggle_settings)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.settings_toggle)
        layout.addLayout(status_row)

        # 可收合的設定區（預設收起，保持畫面乾淨）
        self.settings_frame = self._build_settings()
        self.settings_frame.setVisible(False)
        layout.addWidget(self.settings_frame)
        return card

    def _build_settings(self) -> QWidget:
        """可收合的爬取設定：數值限制、動態網頁備援、範圍規則。"""
        frame = QWidget()
        outer = QVBoxLayout(frame)
        outer.setContentsMargins(0, 6, 0, 0)
        outer.setSpacing(12)
        row = QHBoxLayout()
        row.setSpacing(18)
        outer.addLayout(row)

        defaults = CrawlConfig()  # 先放內建預設，建立完介面後由 reload_settings 套用使用者設定
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 10)
        self.depth_spin.setValue(defaults.max_depth)
        self.pages_spin = QSpinBox()
        self.pages_spin.setRange(1, 1000)
        self.pages_spin.setValue(defaults.max_pages)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.5, 30.0)  # 下限 0.5 秒，避免對網站造成過大負擔
        self.delay_spin.setSingleStep(0.5)
        self.delay_spin.setValue(defaults.delay)
        self.delay_spin.setSuffix(" 秒")
        self.js_check = QCheckBox("文字過少時改用瀏覽器（動態網頁）")
        self.js_check.setChecked(True)

        for label, widget in (("最大深度", self.depth_spin), ("最多頁數", self.pages_spin),
                              ("請求間隔", self.delay_spin)):
            col = QVBoxLayout()
            col.setSpacing(4)
            caption = QLabel(label)
            caption.setObjectName("fieldLabel")
            col.addWidget(caption)
            col.addWidget(widget)
            row.addLayout(col)
        row.addWidget(self.js_check, 0, Qt.AlignBottom)
        row.addStretch(1)

        # 範圍限制：大型網站只想爬某個區塊時使用
        self.path_check = QCheckBox("只爬起始網址所在路徑底下（例如貼 /docs/ 就只爬 /docs/ 之內）")
        self.path_check.setChecked(defaults.stay_in_path)
        outer.addWidget(self.path_check)
        scope_row = QHBoxLayout()
        scope_row.setSpacing(18)
        self.include_edit = QLineEdit()
        self.include_edit.setObjectName("fieldEdit")
        self.include_edit.setPlaceholderText("例如 /products/, */blog/*（用逗號分隔，留空＝不限）")
        self.exclude_edit = QLineEdit()
        self.exclude_edit.setObjectName("fieldEdit")
        self.exclude_edit.setPlaceholderText("例如 /login, /tag/, ?page=（用逗號分隔）")
        for label, widget in (("只包含網址符合（選填）", self.include_edit),
                              ("排除網址符合（選填）", self.exclude_edit)):
            col = QVBoxLayout()
            col.setSpacing(4)
            caption = QLabel(label)
            caption.setObjectName("fieldLabel")
            col.addWidget(caption)
            col.addWidget(widget)
            scope_row.addLayout(col, 1)
        outer.addLayout(scope_row)
        return frame

    def _build_stats(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        self.chip_pages = StatChip("已爬取頁數", "accent")
        self.chip_errors = StatChip("失敗／略過", "danger")
        self.chip_chars = StatChip("文字總字數")
        for chip in (self.chip_pages, self.chip_errors, self.chip_chars):
            row.addWidget(chip, 1)
        return row

    def _build_results_card(self) -> QFrame:
        """下方的結果卡片：沒內容時顯示空狀態，開始爬取後切換成分頁（頁面清單／進度記錄）。"""
        card = QFrame()
        card.setObjectName("card")
        add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(6, 6, 6, 6)

        self.results_stack = QStackedWidget()
        # 視窗高度不夠時由結果區讓出空間；否則展開爬取設定後，上方的輸入框會被壓扁
        self.results_stack.setMinimumHeight(80)
        self.results_stack.addWidget(EmptyState(
            "還沒有內容", "在上方貼上網址並按「開始爬取」，爬到的頁面會即時顯示在這裡。"))

        # 結果分頁：頁面清單＋預覽 / 進度記錄
        self.tabs = QTabWidget()
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["標題", "網址", "字數"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setTextElideMode(Qt.ElideMiddle)  # 長網址從中間省略，頭尾都看得到
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Interactive)  # 標題欄寬可手動拖曳
        header.setSectionResizeMode(1, QHeaderView.Stretch)  # 網址欄吃掉剩餘空間
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(0, 150)
        self.table.itemSelectionChanged.connect(self._on_row_selected)

        self.preview_title = QLabel("")
        self.preview_title.setObjectName("previewTitle")
        self.preview_url = QLabel("")
        self.preview_url.setObjectName("previewUrl")
        self.preview_url.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.preview = QPlainTextEdit()
        self.preview.setObjectName("preview")
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("選擇左側的頁面以預覽文字")
        preview_box = QWidget()
        pv = QVBoxLayout(preview_box)
        pv.setContentsMargins(14, 10, 6, 0)
        pv.setSpacing(2)
        pv.addWidget(self.preview_title)
        pv.addWidget(self.preview_url)

        # 預覽分成「文字」與「連結」兩個分頁：連結另外列出，不混在文字裡
        self.link_table = QTableWidget(0, 3)
        self.link_table.setHorizontalHeaderLabels(["連結文字", "網址", "範圍"])
        self.link_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.link_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.link_table.setShowGrid(False)
        self.link_table.verticalHeader().setVisible(False)
        self.link_table.verticalHeader().setDefaultSectionSize(32)
        self.link_table.setTextElideMode(Qt.ElideMiddle)
        self.link_table.setToolTip("連按兩下用瀏覽器開啟該連結")
        lh = self.link_table.horizontalHeader()
        lh.setSectionResizeMode(0, QHeaderView.Interactive)
        lh.setSectionResizeMode(1, QHeaderView.Stretch)
        lh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.link_table.setColumnWidth(0, 160)
        self.link_table.cellDoubleClicked.connect(self._open_link)
        self.export_links_btn = QPushButton("匯出全部連結（CSV）")
        self.export_links_btn.setObjectName("secondary")
        self.export_links_btn.setEnabled(False)
        self.export_links_btn.clicked.connect(self.export_links)
        link_box = QWidget()
        lb = QVBoxLayout(link_box)
        lb.setContentsMargins(0, 6, 0, 0)
        lb.addWidget(self.link_table, 1)
        lb.addWidget(self.export_links_btn, 0, Qt.AlignRight)

        self.preview_tabs = QTabWidget()
        self.preview_tabs.addTab(self.preview, "文字")
        self.preview_tabs.addTab(link_box, "連結")
        pv.addWidget(self.preview_tabs, 1)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.table)
        splitter.addWidget(preview_box)
        splitter.setSizes([480, 440])
        splitter.setChildrenCollapsible(False)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        log_box = QWidget()
        lv = QVBoxLayout(log_box)
        lv.setContentsMargins(10, 10, 10, 10)
        lv.addWidget(self.log_view)

        self.tabs.addTab(splitter, "頁面")
        self.tabs.addTab(log_box, "進度記錄")
        self.results_stack.addWidget(self.tabs)
        layout.addWidget(self.results_stack)
        return card

    # ------------------------------------------------------------------
    # 動作
    # ------------------------------------------------------------------
    def reload_settings(self) -> None:
        """套用使用者儲存的爬取預設值（爬取中不動，避免打斷正在進行的工作）。"""
        if self._store is None or self._thread is not None:
            return  # 沒有設定檔（測試）或正在爬取中：維持目前畫面上的值
        s: Settings = self._store.load()
        self.depth_spin.setValue(s.crawl_max_depth)
        self.pages_spin.setValue(s.crawl_max_pages)
        self.delay_spin.setValue(s.crawl_delay)
        self.js_check.setChecked(s.crawl_js_fallback)

    def _toggle_settings(self, shown: bool) -> None:
        """展開／收合設定區，並把按鈕上的箭頭切換成 ▴ ／ ▾。"""
        self.settings_frame.setVisible(shown)
        self.settings_toggle.setText("⚙ 爬取設定  ▴" if shown else "⚙ 爬取設定  ▾")

    def _read_config(self) -> CrawlConfig:
        """從介面欄位組出爬取設定。"""
        return CrawlConfig(
            max_depth=self.depth_spin.value(),
            max_pages=self.pages_spin.value(),
            delay=self.delay_spin.value(),
            js_fallback="playwright" if self.js_check.isChecked() else None,
            stay_in_path=self.path_check.isChecked(),
            include=self._split_rules(self.include_edit.text()),
            exclude=self._split_rules(self.exclude_edit.text()),
        )

    @staticmethod
    def _split_rules(text: str) -> list[str]:
        """把逗號（含全形）分隔的規則拆成清單，去掉空白項目。"""
        return [p.strip() for p in text.replace("，", ",").split(",") if p.strip()]

    def is_running(self) -> bool:
        """目前是否正在爬取。"""
        return self._thread is not None

    def start_crawl(self) -> None:
        """開始爬取：驗證網址欄、清空舊結果、啟動背景執行緒並接上各個回報訊號。"""
        if self._thread is not None:
            return  # 已在爬取中（Enter 鍵與按鈕都會呼叫這裡，要防止重複啟動）
        url = self.url_edit.text().strip()
        if not url:
            self.status_label.setText("請先貼上網址")
            self.url_edit.setFocus()
            return

        self._reset_results()
        self._set_running(True)

        thread = CrawlThread(self._crawler_factory, self._read_config(), url, self)
        # 以下訊號都是「背景執行緒 → 主執行緒」，Qt 會自動排隊，不會有執行緒安全問題
        thread.progress.connect(self._on_progress)
        thread.page_found.connect(self._on_page)
        thread.error_found.connect(self._on_error)
        thread.crawl_done.connect(self._on_done)
        thread.crawl_failed.connect(self._on_failed)
        thread.finished.connect(self._on_thread_finished)
        self._thread = thread
        thread.start()

    def stop_crawl(self) -> None:
        """要求停止；爬蟲會在目前這一頁處理完（或等待間隔中）盡快結束。"""
        if self._thread is not None:
            self.stop_btn.setEnabled(False)
            self.status_label.setText("正在停止…")
            self._thread.stop()

    def shutdown(self) -> None:
        """關閉視窗時呼叫：停止並等待背景執行緒，避免程式殘留。"""
        if self._thread is not None:
            self._thread.stop()
            self._thread.wait(10000)

    # ------------------------------------------------------------------
    # 背景執行緒回報
    # ------------------------------------------------------------------
    def _on_progress(self, message: str) -> None:
        """進度訊息：同時寫入記錄分頁，並顯示為目前狀態。"""
        self.log_view.appendPlainText(message)
        self.status_label.setText(message.strip())

    def _on_page(self, page: CrawledPage) -> None:
        """每爬到一頁就即時加入清單。"""
        self._pages.append(page)
        self.export_links_btn.setEnabled(True)
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(page.title or "（無標題）"))
        self.table.setItem(row, 1, QTableWidgetItem(page.url))
        chars = QTableWidgetItem(f"{len(page.text):,}")
        chars.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setItem(row, 2, chars)
        if row == 0:
            self.table.selectRow(0)  # 第一頁自動選取並顯示預覽
        self._refresh_stats()

    def _on_error(self, error: CrawlError) -> None:
        """某一頁失敗或被略過：計數並寫入記錄。"""
        self._error_count += 1
        self.log_view.appendPlainText(f"[失敗] {error.url} — {error.reason}")
        self._refresh_stats()

    def _on_done(self, result: CrawlResult) -> None:
        """爬取結束（正常完成或被停止）：補齊記錄、更新摘要，並通知主視窗。"""
        self.last_result = result
        # 起始網址就不安全等「沒經過回呼」的錯誤，以最終結果為準補齊
        self._error_count = len(result.errors)
        for err in result.errors:
            if f"[失敗] {err.url} — {err.reason}" not in self.log_view.toPlainText():
                self.log_view.appendPlainText(f"[失敗] {err.url} — {err.reason}")
        self._refresh_stats()

        summary = f"成功 {len(result.pages)} 頁，失敗／略過 {len(result.errors)} 頁"
        if result.stopped:
            summary = "已停止。" + summary
        self.status_label.setText(summary)
        if not result.pages:
            self.tabs.setCurrentIndex(1)  # 一頁都沒爬到：直接顯示記錄讓使用者看原因
        self.crawled.emit(result)

    def _on_failed(self, message: str) -> None:
        """爬蟲丟出未預期的例外（程式本身的錯誤，不是網站的問題）：明確告知使用者。"""
        self.log_view.appendPlainText(f"[錯誤] {message}")
        self.status_label.setText("發生未預期的錯誤，詳見進度記錄")
        QMessageBox.warning(self, "爬取失敗", message)

    def _on_thread_finished(self) -> None:
        # QThread 真正結束後才清除，避免還在執行就被回收
        if self._thread is not None:
            self._thread.deleteLater()
            self._thread = None
        self._set_running(False)

    def _on_row_selected(self) -> None:
        """選了表格中的某一頁：在右側顯示它的標題、網址、文字與連結。"""
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        page = self._pages[rows[0].row()]
        self.preview_title.setText(page.title or "（無標題）")
        self.preview_url.setText(page.url)
        self.preview.setPlainText(page.text)
        self._show_links(page)

    def _show_links(self, page: CrawledPage) -> None:
        """在「連結」分頁列出所選頁面的超連結。"""
        self.link_table.setRowCount(0)
        for link in page.links:
            row = self.link_table.rowCount()
            self.link_table.insertRow(row)
            self.link_table.setItem(row, 0, QTableWidgetItem(link.text or "（無文字）"))
            self.link_table.setItem(row, 1, QTableWidgetItem(link.url))
            self.link_table.setItem(row, 2, QTableWidgetItem(link_scope(link, page.url)))
        self.preview_tabs.setTabText(1, f"連結（{len(page.links)}）")

    def _open_link(self, row: int, _column: int) -> None:
        item = self.link_table.item(row, 1)
        if item is not None:
            QDesktopServices.openUrl(QUrl(item.text()))

    def export_links(self) -> None:
        """把所有頁面的連結存成 CSV（含 BOM，Excel 開啟中文不會亂碼）。"""
        if not self._pages:
            return
        path, _ = QFileDialog.getSaveFileName(self, "匯出連結", "links.csv", "CSV 檔案 (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                f.write(links_to_csv(self._pages))
        except OSError as e:
            QMessageBox.warning(self, "匯出失敗", f"無法寫入檔案：{e.strerror or e}")
            return
        self.status_label.setText(f"已匯出連結：{path}")

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------
    def _reset_results(self) -> None:
        """開始新一輪爬取前，清掉上一輪留在畫面上的所有結果。"""
        self._pages.clear()
        self._error_count = 0
        self.last_result = None
        self.table.setRowCount(0)
        self.log_view.clear()
        self.preview.clear()
        self.link_table.setRowCount(0)
        self.preview_tabs.setTabText(1, "連結")
        self.export_links_btn.setEnabled(False)
        self.preview_title.clear()
        self.preview_url.clear()
        self._refresh_stats()
        self.tabs.setCurrentIndex(0)
        self.results_stack.setCurrentWidget(self.tabs)

    def _refresh_stats(self) -> None:
        """依目前資料重算三張統計小卡。"""
        self.chip_pages.set_value(len(self._pages))
        self.chip_errors.set_value(self._error_count)
        self.chip_chars.set_value(sum(len(p.text) for p in self._pages))

    def _set_running(self, running: bool) -> None:
        """切換「爬取中」狀態：停用輸入欄位與開始鈕，啟用停止鈕。"""
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.url_edit.setEnabled(not running)
        for widget in (self.depth_spin, self.pages_spin, self.delay_spin, self.js_check,
                       self.path_check, self.include_edit, self.exclude_edit):
            widget.setEnabled(not running)
        # 範圍 (0, 0) 會顯示忙碌動畫；結束後還原
        self.progress.setRange(0, 0 if running else 1)
        self.progress.setValue(0)
