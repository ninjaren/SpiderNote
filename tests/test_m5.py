"""M5 測試：設定驗證與對話框、全域例外處理、自我檢查模式。"""

import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core.logging_setup import install_excepthooks
from app.core.settings import Settings, SettingsStore


class SettingsValidationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "s.json"
        self.store = SettingsStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def test_wrong_types_fall_back_to_defaults(self):
        self.write({"chunk_chars": "很多", "crawl_delay": None, "crawl_js_fallback": "yes",
                    "ollama_model": 123})
        s = self.store.load()
        d = Settings()
        self.assertEqual((s.chunk_chars, s.crawl_delay, s.crawl_js_fallback, s.ollama_model),
                         (d.chunk_chars, d.crawl_delay, d.crawl_js_fallback, d.ollama_model))

    def test_out_of_range_values_clamped(self):
        self.write({"chunk_chars": 1, "crawl_max_depth": -5, "crawl_max_pages": 10**9,
                    "crawl_delay": 0.0})
        s = self.store.load()
        self.assertEqual(s.chunk_chars, 500)
        self.assertEqual(s.crawl_max_depth, 0)
        self.assertEqual(s.crawl_max_pages, 1000)
        self.assertEqual(s.crawl_delay, 0.5)  # 請求間隔有下限，保護對方網站

    def test_bad_url_reset(self):
        self.write({"ollama_url": "javascript:alert(1)"})
        self.assertEqual(self.store.load().ollama_url, Settings().ollama_url)

    def test_int_accepted_for_float_field(self):
        self.write({"crawl_delay": 2})
        self.assertEqual(self.store.load().crawl_delay, 2.0)

    def test_non_dict_json(self):
        self.write([1, 2, 3])
        self.assertEqual(self.store.load(), Settings())


class ExcepthookTest(unittest.TestCase):
    def setUp(self):
        # 記錄檔導向暫存資料夾，測試不會污染使用者真正的 app.log
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.dict(os.environ, {"APPDATA": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._close_logger)

    @staticmethod
    def _close_logger():
        logger = logging.getLogger("webcrawler")
        for h in list(logger.handlers):
            h.close()
            logger.removeHandler(h)

    def tearDown(self):
        self._close_logger()  # 先關檔案，Windows 才能刪除暫存資料夾
        self.tmp.cleanup()

    def test_uncaught_exception_logged_and_reported(self):
        original_hook, original_thread_hook = sys.excepthook, threading.excepthook
        messages = []
        try:
            install_excepthooks(messages.append)
            try:
                raise ValueError("測試用例外")
            except ValueError:
                sys.excepthook(*sys.exc_info())
            self.assertEqual(messages, ["ValueError: 測試用例外"])
            # 執行緒內的未處理例外也要走同一條路
            t = threading.Thread(target=lambda: 1 / 0)
            t.start()
            t.join()
            self.assertEqual(messages[-1].split(":")[0], "ZeroDivisionError")
        finally:
            sys.excepthook, threading.excepthook = original_hook, original_thread_hook
            logger = logging.getLogger("webcrawler")
            for h in list(logger.handlers):
                h.close()
                logger.removeHandler(h)

    def test_keyboard_interrupt_not_reported(self):
        original = sys.excepthook
        messages = []
        try:
            install_excepthooks(messages.append)
            sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
            self.assertEqual(messages, [])
        finally:
            sys.excepthook = original
            logger = logging.getLogger("webcrawler")
            for h in list(logger.handlers):
                h.close()
                logger.removeHandler(h)


class SelftestTest(unittest.TestCase):
    def test_selftest_mode_passes(self):
        """用子行程執行 main.py --selftest，確認插件載入與三種匯出都正常。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.txt"
            proc = subprocess.run([sys.executable, os.path.join(ROOT, "main.py"), "--selftest", str(out)],
                                  capture_output=True, timeout=120)
            report = out.read_text(encoding="utf-8") if out.exists() else proc.stderr.decode("utf-8", "replace")
            self.assertEqual(proc.returncode, 0, report)
            self.assertIn("SELFTEST OK", report)


try:
    from PySide6.QtWidgets import QApplication

    from app.ui import settings_dialog as dialog_module
    from app.ui.main_window import MainWindow
    from app.ui.settings_dialog import SettingsDialog

    HAS_QT = True
except ImportError:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安裝 PySide6")
class SettingsDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SettingsStore(Path(self.tmp.name) / "s.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_keeps_other_fields(self):
        self.store.save(Settings(ollama_model="qwen3:8b", last_instruction="摘要"))
        dlg = SettingsDialog(self.store)
        dlg.url_edit.setText("http://192.168.1.5:11434/")
        dlg.chunk_spin.setValue(2000)
        dlg.depth_spin.setValue(1)
        dlg.pages_spin.setValue(10)
        dlg.delay_spin.setValue(2.5)
        dlg.js_check.setChecked(False)
        dlg._save()
        s = self.store.load()
        self.assertEqual(s.ollama_url, "http://192.168.1.5:11434")  # 結尾斜線被去除
        self.assertEqual((s.chunk_chars, s.crawl_max_depth, s.crawl_max_pages, s.crawl_delay, s.crawl_js_fallback),
                         (2000, 1, 10, 2.5, False))
        self.assertEqual((s.ollama_model, s.last_instruction), ("qwen3:8b", "摘要"))  # 其他欄位保留

    def test_invalid_url_rejected(self):
        shown = []
        original = dialog_module.QMessageBox.warning
        dialog_module.QMessageBox.warning = lambda *a, **k: shown.append(a[1])
        try:
            dlg = SettingsDialog(self.store)
            dlg.url_edit.setText("localhost:11434")
            dlg._save()
        finally:
            dialog_module.QMessageBox.warning = original
        self.assertEqual(shown, ["位址不正確"])
        self.assertFalse(self.store.path.exists())  # 不合法時不寫檔

    def test_reset_to_defaults(self):
        self.store.save(Settings(chunk_chars=9000, crawl_max_pages=7))
        dlg = SettingsDialog(self.store)
        self.assertEqual(dlg.chunk_spin.value(), 9000)
        dlg._load(Settings())
        self.assertEqual(dlg.chunk_spin.value(), Settings().chunk_chars)

    def test_main_window_applies_saved_defaults(self):
        self.store.save(Settings(crawl_max_depth=1, crawl_max_pages=5, crawl_delay=3.0, crawl_js_fallback=False))
        w = MainWindow(settings_store=self.store)
        page = w.crawl_page
        self.assertEqual((page.depth_spin.value(), page.pages_spin.value(), page.delay_spin.value()), (1, 5, 3.0))
        self.assertFalse(page.js_check.isChecked())
        # 設定被改後呼叫 reload_settings 會套用
        self.store.save(Settings(crawl_max_depth=4))
        page.reload_settings()
        self.assertEqual(page.depth_spin.value(), 4)


if __name__ == "__main__":
    unittest.main()
