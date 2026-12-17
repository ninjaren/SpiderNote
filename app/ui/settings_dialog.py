"""設定對話框：集中管理會被記住的預設值（LLM 位址、分段大小、爬取預設值）。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.settings import Settings, SettingsStore
from app.services.browser_setup import BrowserSetupError, install_browser


class _InstallThread(QThread):
    """背景下載瀏覽器，避免畫面卡住。"""

    line = Signal(str)
    done = Signal(str)  # 空字串代表成功，否則為錯誤訊息

    def run(self) -> None:
        try:
            install_browser(self.line.emit)
        except BrowserSetupError as e:
            self.done.emit(str(e))
        except Exception as e:
            self.done.emit(f"{type(e).__name__}: {e}")
        else:
            self.done.emit("")


class SettingsDialog(QDialog):
    """設定對話框：按「儲存」才寫入設定檔，按「取消」不改任何東西。"""

    def __init__(self, store: SettingsStore, parent: QWidget | None = None):
        super().__init__(parent)
        self._store = store
        self.setWindowTitle("設定")
        self.setMinimumWidth(520)
        self._build_ui()
        self._load(store.load())

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)

        title = QLabel("設定")
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)

        self.url_edit = QLineEdit()
        self.url_edit.setObjectName("fieldEdit")
        self.url_edit.setPlaceholderText("http://localhost:11434")
        self.chunk_spin = QSpinBox()
        self.chunk_spin.setRange(500, 20000)
        self.chunk_spin.setSingleStep(500)
        self.chunk_spin.setSuffix(" 字")
        self.chunk_spin.setToolTip("長文會依這個大小切段送給 LLM。調大需要較大的模型上下文，調小則呼叫次數變多")
        self.depth_spin = QSpinBox()
        self.depth_spin.setRange(0, 10)
        self.pages_spin = QSpinBox()
        self.pages_spin.setRange(1, 1000)
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.5, 30.0)  # 下限 0.5 秒，避免對網站造成過大負擔
        self.delay_spin.setSingleStep(0.5)
        self.delay_spin.setSuffix(" 秒")
        self.js_check = QCheckBox("文字過少時改用瀏覽器（需安裝 Playwright）")

        form.addRow(self._section("LLM（本機 Ollama）"))
        form.addRow("Ollama 位址", self.url_edit)
        form.addRow("分段大小", self.chunk_spin)
        form.addRow(self._section("爬取預設值"))
        form.addRow("最大深度", self.depth_spin)
        form.addRow("最多頁數", self.pages_spin)
        form.addRow("請求間隔", self.delay_spin)
        form.addRow("", self.js_check)
        self.install_btn = QPushButton("下載動態網頁瀏覽器（約 120MB）")
        self.install_btn.setObjectName("secondary")
        self.install_btn.setToolTip("動態網頁備援需要 Chromium 瀏覽器；只需下載一次")
        self.install_btn.clicked.connect(self._install_browser)
        self.install_status = QLabel("")
        self.install_status.setObjectName("status")
        self.install_status.setWordWrap(True)
        form.addRow("", self.install_btn)
        form.addRow("", self.install_status)
        layout.addLayout(form)

        note = QLabel("設定檔位置：" + str(self._store.path))
        note.setObjectName("pageHint")
        note.setWordWrap(True)
        note.setTextInteractionFlags(Qt.TextSelectableByMouse)  # 可選取複製路徑
        layout.addWidget(note)

        row = QHBoxLayout()
        reset_btn = QPushButton("恢復預設")
        reset_btn.setObjectName("secondary")
        reset_btn.clicked.connect(lambda: self._load(Settings()))
        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("儲存")
        save_btn.setObjectName("primary")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save)
        row.addWidget(reset_btn)
        row.addStretch(1)
        row.addWidget(cancel_btn)
        row.addWidget(save_btn)
        layout.addLayout(row)

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("previewTitle")
        return label

    def _load(self, s: Settings) -> None:
        """把設定值填入各欄位（初次開啟與「恢復預設」共用）。"""
        self.url_edit.setText(s.ollama_url)
        self.chunk_spin.setValue(s.chunk_chars)
        self.depth_spin.setValue(s.crawl_max_depth)
        self.pages_spin.setValue(s.crawl_max_pages)
        self.delay_spin.setValue(s.crawl_delay)
        self.js_check.setChecked(s.crawl_js_fallback)

    def _install_browser(self) -> None:
        """使用者按下按鈕才下載瀏覽器。"""
        self.install_btn.setEnabled(False)
        self.install_status.setText("下載中，請稍候（約 120MB）…")
        self._install_thread = _InstallThread(self)
        self._install_thread.line.connect(lambda s: self.install_status.setText(s[:90]))
        self._install_thread.done.connect(self._on_install_done)
        self._install_thread.start()

    def _on_install_done(self, error: str) -> None:
        """下載結束（在主執行緒執行）：恢復按鈕並顯示結果。error 為空字串代表成功。"""
        self.install_btn.setEnabled(True)
        self.install_status.setText(f"失敗：{error}" if error else "瀏覽器已安裝，動態網頁備援可以使用了")

    def done(self, result: int) -> None:  # noqa: D401  覆寫 QDialog.done：下載中關閉視窗時先等執行緒結束
        thread = getattr(self, "_install_thread", None)
        if thread is not None and thread.isRunning():
            thread.wait(600000)
        super().done(result)

    def _save(self) -> None:
        """驗證並儲存。位址格式錯誤或寫檔失敗時留在對話框，讓使用者修正。"""
        url =self.url_edit.text().strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            QMessageBox.warning(self, "位址不正確", "Ollama 位址必須以 http:// 或 https:// 開頭。")
            self.url_edit.setFocus()
            return
        # 先讀取現有設定再覆蓋這裡管理的欄位，保留其他欄位（已選模型、上次指令）
        s = self._store.load()
        s.ollama_url = url
        s.chunk_chars = self.chunk_spin.value()
        s.crawl_max_depth = self.depth_spin.value()
        s.crawl_max_pages = self.pages_spin.value()
        s.crawl_delay = self.delay_spin.value()
        s.crawl_js_fallback = self.js_check.isChecked()
        try:
            self._store.save(s)
        except OSError as e:
            QMessageBox.warning(self, "儲存失敗", f"無法寫入設定檔：{e.strerror or e}")
            return
        self.accept()
