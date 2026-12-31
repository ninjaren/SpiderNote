"""視窗測試：以離屏模式（不顯示畫面）驗證按鈕、背景執行緒與結果顯示。"""

import os
import sys
import tempfile
import threading
from pathlib import Path
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QWidget
except ImportError:  # 沒裝 PySide6 就跳過整個檔案
    raise unittest.SkipTest("未安裝 PySide6")

from app.core.models import FetchResult
from app.services.crawler import Crawler
from app.core.settings import SettingsStore
from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme

LONG = "這是測試內容。" * 30
BASE = "http://fake.test"


class SlowFakeFetcher:
    """假抓取器：可用 gate 事件卡住，用來測試『爬取中』與『停止』。"""

    def __init__(self, gate: threading.Event | None = None):
        self.gate = gate

    def fetch(self, url, policy):
        if self.gate is not None:
            self.gate.wait(5)
        return FetchResult(url, f"<html><title>測試頁</title><body><p>{LONG}</p></body></html>")

    def close(self):
        pass


def make_factory(fetcher):
    def factory(config, **callbacks):
        config.allow_private = True  # 假網域無法解析 DNS
        config.respect_robots = False
        config.delay = 0
        return Crawler(config, fetcher=fetcher, **callbacks)
    return factory


class FakeProvider:
    """假 LLM 供應商：不連網，立刻回傳固定文字。"""

    def __init__(self, fail=False, gate=None):
        self.fail, self.gate = fail, gate
        self.calls = []

    def list_models(self):
        return ["nomic-embed-text:latest", "fake-model"]

    def generate(self, instruction, text, on_chunk=None, cancel=None):
        from app.core.errors import LLMCancelled, LLMError
        self.calls.append((instruction, text))
        if self.fail:
            raise LLMError("模型壞了")
        if self.gate is not None:
            self.gate.wait(5)
        if cancel is not None and cancel.is_set():
            raise LLMCancelled()
        if on_chunk:
            on_chunk("整理")
            on_chunk("結果")
        return "整理結果"


_TMP = tempfile.TemporaryDirectory()  # 測試用設定檔放暫存資料夾，不碰真實使用者設定


def make_window(factory, provider=None):
    provider = provider or FakeProvider()
    store = SettingsStore(Path(_TMP.name) / "settings.json")
    w = MainWindow(factory, provider_factory=lambda settings, model, url: provider, settings_store=store)
    w.fake_provider = provider
    return w


def wait_until(cond, timeout_ms=5000):
    """進入 Qt 事件迴圈等待，直到 cond() 為真或逾時。"""
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: loop.quit() if cond() else None)
    timer.start(20)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    timer.stop()
    return cond()


class MainWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_empty_url_does_not_start(self):
        w = make_window(make_factory(SlowFakeFetcher()))
        p = w.crawl_page
        p.url_edit.setText("   ")
        p.start_btn.click()
        self.assertIsNone(p._thread)
        self.assertIn("貼上網址", p.status_label.text())

    def test_expanded_settings_not_squashed(self):
        """展開爬取設定時，即使視窗縮到最小，設定區的元件也不能被壓扁。"""
        apply_theme(self.app)  # 欄位高度由樣式表決定，要套用主題才測得準
        self.addCleanup(self.app.setStyleSheet, "")
        w = make_window(make_factory(SlowFakeFetcher()))
        w.show()
        self.addCleanup(w.close)
        w.crawl_page.settings_toggle.setChecked(True)
        for height in (w.minimumHeight(), 780):  # 最小高度與預設高度
            w.resize(1180, height)
            self.app.processEvents()
            for child in w.crawl_page.settings_frame.findChildren(QWidget):
                if child.isVisible():
                    self.assertGreaterEqual(child.height(), child.minimumSizeHint().height(),
                                            f"視窗高 {height} 時 {type(child).__name__} 被壓扁")

    def test_crawl_shows_result_and_restores_buttons(self):
        w = make_window(make_factory(SlowFakeFetcher()))
        p = w.crawl_page
        p.depth_spin.setValue(0)
        p.url_edit.setText(BASE + "/")
        p.start_btn.click()
        self.assertTrue(p.stop_btn.isEnabled())  # 爬取中：停止鈕可按、開始鈕停用
        self.assertFalse(p.start_btn.isEnabled())
        self.assertTrue(wait_until(lambda: p._thread is None))
        self.assertEqual(p.table.rowCount(), 1)
        self.assertEqual(p.table.item(0, 0).text(), "測試頁")
        self.assertIn("這是測試內容", p.preview.toPlainText())  # 第一頁自動選取並預覽
        self.assertEqual(p.chip_pages._value.text(), "1")
        self.assertTrue(p.start_btn.isEnabled())
        self.assertFalse(p.stop_btn.isEnabled())
        self.assertIn("成功 1 頁", p.status_label.text())

    def test_stop_button_stops_crawl(self):
        gate = threading.Event()
        w = make_window(make_factory(SlowFakeFetcher(gate)))
        p = w.crawl_page
        p.url_edit.setText(BASE + "/")
        p.start_btn.click()
        wait_until(lambda: False, 200)  # 讓背景執行緒先跑起來
        p.stop_btn.click()
        gate.set()  # 放行被卡住的抓取
        self.assertTrue(wait_until(lambda: p._thread is None))
        self.assertTrue(p.start_btn.isEnabled())

    def test_unexpected_exception_shown(self):
        class Boom:
            def fetch(self, url, policy):
                raise RuntimeError("炸了")

            def close(self):
                pass

        w = make_window(make_factory(Boom()))
        p = w.crawl_page
        # 把會跳出的對話框換成記錄，避免測試被卡住
        from app.ui.pages import crawl_page as main_window
        shown = []
        original = main_window.QMessageBox.warning
        main_window.QMessageBox.warning = lambda *a, **k: shown.append(a[2])
        try:
            p.url_edit.setText(BASE + "/")
            p.start_btn.click()
            self.assertTrue(wait_until(lambda: p._thread is None))
        finally:
            main_window.QMessageBox.warning = original
        self.assertTrue(shown and "炸了" in shown[0])
        self.assertIn("錯誤", p.log_view.toPlainText())


class PolishPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def crawled_window(self, provider=None):
        """建立視窗並完成一次爬取，回傳整理頁已就緒的視窗。"""
        w = make_window(make_factory(SlowFakeFetcher()), provider)
        w.crawl_page.depth_spin.setValue(0)
        w.crawl_page.url_edit.setText(BASE + "/")
        w.crawl_page.start_btn.click()
        self.assertTrue(wait_until(lambda: w.crawl_page._thread is None))
        return w

    def test_step2_enabled_only_after_crawl(self):
        w = make_window(make_factory(SlowFakeFetcher()))
        self.assertFalse(w._step_buttons[1].isEnabled())
        w = self.crawled_window()
        self.assertTrue(w._step_buttons[1].isEnabled())
        self.assertIn("這是測試內容", w.polish_page.source_view.toPlainText())

    def test_models_listed_excluding_embedding(self):
        w = self.crawled_window()
        pp = w.polish_page
        self.assertTrue(wait_until(lambda: pp.model_combo.count() > 0))
        items = [pp.model_combo.itemText(i) for i in range(pp.model_combo.count())]
        self.assertEqual(items, ["fake-model"])  # 嵌入模型被排除

    def test_polish_flow_hands_result_to_export_page(self):
        w = self.crawled_window()
        pp = w.polish_page
        wait_until(lambda: pp.model_combo.count() > 0)
        # 整理前，編輯頁先放著原始爬取文字
        self.assertIn("這是測試內容", w.export_page.current_text())
        pp.start_btn.click()
        self.assertTrue(pp.cancel_btn.isEnabled())
        self.assertTrue(wait_until(lambda: pp._polish_thread is None))
        self.assertEqual(pp.editor.toPlainText(), "整理結果")
        self.assertTrue(pp.editor.isReadOnly())  # 修改在下一步進行
        self.assertEqual(pp.chip_result._value.text(), "4")
        self.assertFalse(pp.next_btn.isHidden())
        # 指令與來源文字都有交給 LLM
        instruction, text = w.fake_provider.calls[0]
        self.assertIn("摘要", instruction)
        self.assertIn("這是測試內容", text)
        # 結果已載入編輯頁
        self.assertEqual(w.export_page.current_text(), "整理結果")
        # 「前往編輯與匯出」切到步驟 3
        pp.next_btn.click()
        self.assertIs(w._stack.currentWidget(), w.export_page)
        self.assertTrue(w._step_buttons[2].isChecked())

    def test_failure_shown(self):
        from app.ui.pages import polish_page
        w = self.crawled_window(FakeProvider(fail=True))
        pp = w.polish_page
        wait_until(lambda: pp.model_combo.count() > 0)
        shown = []
        original = polish_page.QMessageBox.warning
        polish_page.QMessageBox.warning = lambda *a, **k: shown.append(a[2])
        try:
            pp.start_btn.click()
            self.assertTrue(wait_until(lambda: pp._polish_thread is None))
        finally:
            polish_page.QMessageBox.warning = original
        self.assertTrue(shown and "模型壞了" in shown[0])
        self.assertTrue(pp.start_btn.isEnabled())

    def test_cancel(self):
        gate = threading.Event()
        w = self.crawled_window(FakeProvider(gate=gate))
        pp = w.polish_page
        wait_until(lambda: pp.model_combo.count() > 0)
        pp.start_btn.click()
        wait_until(lambda: False, 200)
        pp.cancel_btn.click()
        gate.set()
        self.assertTrue(wait_until(lambda: pp._polish_thread is None))
        self.assertIn("已取消", pp.status_label.text())

    def test_empty_instruction_blocked(self):
        w = self.crawled_window()
        pp = w.polish_page
        wait_until(lambda: pp.model_combo.count() > 0)
        pp.instruction_edit.setPlainText("   ")
        pp.start_btn.click()
        self.assertIsNone(pp._polish_thread)
        self.assertIn("指令", pp.status_label.text())


if __name__ == "__main__":
    unittest.main()
