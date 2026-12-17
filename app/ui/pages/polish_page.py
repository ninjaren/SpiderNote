"""步驟 2：LLM 整理。

把爬到的文字交給 LLM 依指令整理，結果即時串流到下方的編輯區，整理完可直接修改。
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.interfaces import LLMProvider
from app.core.models import CrawlResult
from app.core.settings import Settings, SettingsStore
from app.services.formatting import format_pages
from app.services.llm_factory import create_provider
from app.services.polish import PRESETS

from ..polish_threads import ModelsThread, PolishThread
from ..theme import add_shadow
from ..widgets import StatChip

# 建立供應商的工廠：(設定, 模型, 位址) -> 供應商。測試時可換成假的
ProviderFactory = Callable[[Settings, str | None, str | None], LLMProvider]


def default_provider_factory(settings: Settings, model: str | None = None, url: str | None = None) -> LLMProvider:
    """預設的供應商工廠：依設定建立真正的 LLM 供應商。"""
    return create_provider(settings, model=model, url=url)


class PolishPage(QWidget):
    """步驟 2 的頁面：選指令與模型 → 背景整理 → 串流顯示結果。

    本頁不直接認識 Ollama，只透過 provider_factory 取得 LLMProvider 介面。
    """

    polished = Signal(str)  # 整理完成，帶出結果文字（供編輯與匯出步驟使用）
    request_edit = Signal()  # 使用者按下「前往編輯與匯出」

    def __init__(self, settings_store: SettingsStore, provider_factory: ProviderFactory = default_provider_factory):
        super().__init__()
        self.setObjectName("page")  # 讓 QSS 的 QWidget#page 規則能套用背景色
        self._store = settings_store
        self._settings = settings_store.load()  # 記憶體中的設定副本；整理時會更新並存回檔案
        self._provider_factory = provider_factory
        self._source_text = ""  # 爬取結果合併後的文字，是整理的輸入
        # 背景執行緒的參照；None 代表目前沒有在執行（用來防止重複啟動）
        self._polish_thread: PolishThread | None = None
        self._models_thread: ModelsThread | None = None
        self._models_loaded_once = False  # 第一次拿到文字時才查詢模型，避免一啟動就連線
        self._build_ui()

    # ------------------------------------------------------------------
    # 建立介面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(16)

        title = QLabel("LLM 整理")
        title.setObjectName("pageTitle")
        hint = QLabel("選擇或撰寫整理指令，讓本機 LLM 把爬到的文字整理好；整理完成後到「編輯與匯出」做最後修改。")
        hint.setObjectName("pageHint")
        root.addWidget(title)
        root.addWidget(hint)
        root.addWidget(self._build_control_card())
        root.addLayout(self._build_stats())
        root.addWidget(self._build_result_card(), 1)

    def _build_control_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 14)
        layout.setSpacing(10)

        # 指令範本與指令內容
        preset_row = QHBoxLayout()
        label = QLabel("整理指令")
        label.setObjectName("fieldLabel")
        self.preset_combo = QComboBox()
        for p in PRESETS:
            self.preset_combo.addItem(p.name)
        self.preset_combo.addItem("自訂")
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self.merge_check = QCheckBox("分段後合併成一份")
        self.merge_check.setToolTip("文字太長會被切成多段處理；勾選後最後再合併成一份完整結果（適合摘要）")
        preset_row.addWidget(label)
        preset_row.addWidget(self.preset_combo)
        preset_row.addStretch(1)
        preset_row.addWidget(self.merge_check)
        layout.addLayout(preset_row)

        self.instruction_edit = QPlainTextEdit()
        self.instruction_edit.setObjectName("textBox")
        self.instruction_edit.setFixedHeight(76)
        self.instruction_edit.setPlaceholderText("例如：請把內容整理成條列式重點")
        self.instruction_edit.textChanged.connect(self._on_instruction_edited)
        layout.addWidget(self.instruction_edit)

        # 模型列
        model_row = QHBoxLayout()
        model_label = QLabel("模型")
        model_label.setObjectName("fieldLabel")
        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(200)
        self.refresh_btn = QPushButton("重新整理模型")
        self.refresh_btn.setObjectName("secondary")
        self.refresh_btn.clicked.connect(self.refresh_models)
        self.model_status = QLabel("")
        self.model_status.setObjectName("status")
        model_row.addWidget(model_label)
        model_row.addWidget(self.model_combo)
        model_row.addWidget(self.refresh_btn)
        model_row.addWidget(self.model_status, 1)
        layout.addLayout(model_row)

        # 操作列
        action_row = QHBoxLayout()
        action_row.setSpacing(10)
        self.start_btn = QPushButton("✦  開始整理")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setEnabled(False)  # 有來源文字後才可按
        self.start_btn.clicked.connect(self.start_polish)
        self.cancel_btn = QPushButton("■  取消")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_polish)
        self.next_btn = QPushButton("前往編輯與匯出  →")
        self.next_btn.setObjectName("secondary")
        self.next_btn.setVisible(False)  # 整理完成後才出現
        self.next_btn.clicked.connect(self.request_edit.emit)
        self.status_label = QLabel("請先到「爬取網頁」取得文字")
        self.status_label.setObjectName("status")
        action_row.addWidget(self.start_btn)
        action_row.addWidget(self.cancel_btn)
        action_row.addWidget(self.next_btn)
        action_row.addWidget(self.status_label, 1)
        layout.addLayout(action_row)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        # 套用預設範本與上次的指令
        self._apply_initial_instruction()
        return card

    def _build_stats(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        self.chip_source = StatChip("來源字數", "accent")
        self.chip_result = StatChip("整理後字數")
        for chip in (self.chip_source, self.chip_result):
            row.addWidget(chip, 1)
        return row

    def _build_result_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        add_shadow(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(6, 6, 6, 6)

        self.tabs = QTabWidget()
        self.editor = QPlainTextEdit()  # 整理結果（串流顯示）；修改請到下一步的編輯區
        self.editor.setObjectName("preview")
        self.editor.setReadOnly(True)
        self.editor.setPlaceholderText("整理結果會即時顯示在這裡。")
        self.editor.textChanged.connect(self._update_result_count)
        self.source_view = QPlainTextEdit()  # 原始文字：唯讀，方便對照
        self.source_view.setObjectName("preview")
        self.source_view.setReadOnly(True)
        self.tabs.addTab(self.editor, "整理結果")
        self.tabs.addTab(self.source_view, "原始文字")
        layout.addWidget(self.tabs)
        return card

    # ------------------------------------------------------------------
    # 來源文字
    # ------------------------------------------------------------------
    def set_source(self, result: CrawlResult) -> None:
        """接收爬取結果，作為整理的來源文字。"""
        self._source_text = format_pages(result.pages)
        self.source_view.setPlainText(self._source_text)
        self.chip_source.set_value(len(self._source_text))
        has_text = bool(self._source_text.strip())
        self.start_btn.setEnabled(has_text and self._polish_thread is None)
        self.status_label.setText("可以開始整理" if has_text else "爬取結果沒有文字可整理")
        if not self._models_loaded_once:
            self.refresh_models()  # 第一次拿到文字時才去查模型，避免啟動就連線

    # ------------------------------------------------------------------
    # 模型
    # ------------------------------------------------------------------
    def reload_settings(self) -> None:
        """設定對話框儲存後呼叫：重新讀取設定，位址有變就重新查詢模型。"""
        old_url = self._settings.ollama_url
        self._settings = self._store.load()
        if self._models_loaded_once and self._settings.ollama_url != old_url:
            self.refresh_models()

    def refresh_models(self) -> None:
        if self._models_thread is not None:
            return
        self._models_loaded_once = True
        self.refresh_btn.setEnabled(False)
        self._set_model_status("正在查詢模型…", ok=None)
        provider = self._provider_factory(self._settings, None, self._settings.ollama_url)
        thread = ModelsThread(provider, self)
        thread.models_loaded.connect(self._on_models_loaded)
        thread.models_failed.connect(self._on_models_failed)
        thread.finished.connect(self._on_models_thread_finished)
        self._models_thread = thread
        thread.start()

    def _on_models_loaded(self, names: list) -> None:
        # 嵌入模型（embed）不能拿來整理文字，從選單排除
        names = [n for n in names if "embed" not in n.lower()]
        self.model_combo.clear()
        self.model_combo.addItems(names)
        if not names:
            self._set_model_status("已連線，但沒有可用的模型（可用 ollama pull 下載）", ok=False)
            return
        saved = self._settings.ollama_model
        if saved in names:  # 上次用過的模型還在，就沿用；否則維持清單第一個
            self.model_combo.setCurrentText(saved)
        self._set_model_status(f"已連線，共 {len(names)} 個模型", ok=True)

    def _on_models_failed(self, message: str) -> None:
        """連不上 Ollama 等：清空選單並把原因顯示在狀態列。"""
        self.model_combo.clear()
        self._set_model_status(message, ok=False)

    def _on_models_thread_finished(self) -> None:
        # QThread 真正結束後才清除參照；若在 run 還沒結束時就丟掉，執行緒物件會被提前回收而當機
        if self._models_thread is not None:
            self._models_thread.deleteLater()
            self._models_thread = None
        self.refresh_btn.setEnabled(True)

    def _set_model_status(self, message: str, ok: bool | None) -> None:
        """顯示模型狀態；ok 決定顏色：True 綠（成功）、False 紅（失敗）、None 灰（進行中）。"""
        self.model_status.setText(message)
        self.model_status.setObjectName({True: "okText", False: "warnText", None: "status"}[ok])
        self.model_status.style().unpolish(self.model_status)  # 改 objectName 後要重新套樣式
        self.model_status.style().polish(self.model_status)

    # ------------------------------------------------------------------
    # 指令
    # ------------------------------------------------------------------
    def _apply_initial_instruction(self) -> None:
        """開啟時的預設指令：有上次用過的就沿用（視為自訂），否則套用第一個內建範本。"""
        if self._settings.last_instruction:
            self.instruction_edit.setPlainText(self._settings.last_instruction)
            self.preset_combo.setCurrentIndex(self.preset_combo.count() - 1)  # 視為自訂
            self._on_instruction_edited()
        else:
            self._on_preset_changed(0)

    def _on_preset_changed(self, index: int) -> None:
        """範本選單變更。最後一項是「自訂」，不在 PRESETS 內，所以 index 會 >= len(PRESETS)。"""
        if index < len(PRESETS):  # 選了內建範本：填入指令並套用合併預設
            preset = PRESETS[index]
            self.instruction_edit.blockSignals(True)  # 避免觸發「已手動修改」判斷
            self.instruction_edit.setPlainText(preset.instruction)
            self.instruction_edit.blockSignals(False)
            self.merge_check.setChecked(preset.merge)

    def _on_instruction_edited(self) -> None:
        """使用者手動改了指令內容：範本選單切到「自訂」。"""
        custom = self.preset_combo.count() - 1
        if self.preset_combo.currentIndex() != custom:
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(custom)
            self.preset_combo.blockSignals(False)

    # ------------------------------------------------------------------
    # 整理
    # ------------------------------------------------------------------
    def is_running(self) -> bool:
        return self._polish_thread is not None

    def start_polish(self) -> None:
        """開始整理：先驗證輸入、必要時確認覆蓋，再啟動背景執行緒。"""
        if self._polish_thread is not None:
            return  # 已在整理中，忽略重複點擊
        instruction = self.instruction_edit.toPlainText().strip()
        model = self.model_combo.currentText().strip()
        if not self._source_text.strip():
            self.status_label.setText("沒有可整理的文字")
            return
        if not instruction:
            self.status_label.setText("請先輸入整理指令")
            self.instruction_edit.setFocus()
            return
        if not model:
            self.status_label.setText("請先選擇模型（確認 Ollama 已啟動後按「重新整理模型」）")
            return
        if self.editor.toPlainText().strip():
            answer = QMessageBox.question(
                self, "覆蓋目前的內容？", "已有整理結果，重新整理會覆蓋掉。要繼續嗎？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return

        # 記住這次的選擇
        self._settings.ollama_model = model
        self._settings.last_instruction = instruction
        self._store.save(self._settings)

        provider = self._provider_factory(self._settings, model, self._settings.ollama_url)
        thread = PolishThread(provider, self._source_text, instruction, self.merge_check.isChecked(),
                              self._settings.chunk_chars, self)
        # 背景執行緒只透過訊號與畫面溝通，不直接碰任何視窗元件
        thread.progress.connect(self._on_progress)
        thread.text.connect(self._on_text)
        thread.reset.connect(self.editor.clear)
        thread.polish_done.connect(self._on_done)
        thread.polish_failed.connect(self._on_failed)
        thread.polish_cancelled.connect(self._on_cancelled)
        thread.finished.connect(self._on_thread_finished)
        self._polish_thread = thread

        self.editor.clear()
        self.next_btn.setVisible(False)
        self.tabs.setCurrentWidget(self.editor)
        self._set_running(True)
        thread.start()

    def cancel_polish(self) -> None:
        """要求取消；實際結束時機由背景執行緒決定，結束後會觸發 _on_cancelled。"""
        if self._polish_thread is not None:
            self.cancel_btn.setEnabled(False)
            self.status_label.setText("正在取消…")
            self._polish_thread.cancel()

    def shutdown(self) -> None:
        """關閉視窗時呼叫：取消並等待背景執行緒結束。"""
        if self._polish_thread is not None:
            self._polish_thread.cancel()
            self._polish_thread.wait(10000)
        if self._models_thread is not None:
            self._models_thread.wait(5000)

    # ------------------------------------------------------------------
    # 背景執行緒回報
    # ------------------------------------------------------------------
    def _on_progress(self, message: str) -> None:
        self.status_label.setText(message)

    def _on_text(self, piece: str) -> None:
        """串流輸出：附加到編輯區尾端並捲動到最新內容。"""
        self.editor.moveCursor(QTextCursor.End)
        self.editor.insertPlainText(piece)
        self.editor.ensureCursorVisible()

    def _on_done(self, result: str) -> None:
        self.editor.setPlainText(result)  # 以最終結果為準
        self.status_label.setText("整理完成，可以前往編輯與匯出")
        self.next_btn.setVisible(True)
        self.polished.emit(result)

    def _on_failed(self, message: str) -> None:
        self.status_label.setText("整理失敗")
        QMessageBox.warning(self, "整理失敗", message)

    def _on_cancelled(self) -> None:
        self.status_label.setText("已取消（已產生的內容保留在上方）")

    def _on_thread_finished(self) -> None:
        if self._polish_thread is not None:
            self._polish_thread.deleteLater()
            self._polish_thread = None
        self._set_running(False)

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------
    def _update_result_count(self) -> None:
        self.chip_result.set_value(len(self.editor.toPlainText()))

    def current_text(self) -> str:
        """目前顯示的整理結果。"""
        return self.editor.toPlainText()

    def _set_running(self, running: bool) -> None:
        """切換「整理中」狀態：整理期間鎖住輸入欄位，避免執行到一半被改動。"""
        self.start_btn.setEnabled(not running and bool(self._source_text.strip()))
        self.cancel_btn.setEnabled(running)
        for widget in (self.preset_combo, self.instruction_edit, self.model_combo, self.merge_check,
                       self.refresh_btn):
            widget.setEnabled(not running)
        # 範圍 (0, 0) 會讓進度條顯示來回移動的忙碌動畫；結束後還原為靜止
        self.progress.setRange(0, 0 if running else 1)
        self.progress.setValue(0)
