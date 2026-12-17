"""M4 測試：匯出器、PDF 中文、匯出服務，以及編輯與匯出頁面。"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.errors import ExportError
from app.core.interfaces import Exporter
from app.core.markdown_utils import preserve_linebreaks
from app.services.export import available_exporters, export_to_file, suggest_filename

MD = "# 標題\n\n第一行\n第二行\n\n- 項目一\n- 項目二\n\n```\nprint('程式碼')\n```\n"


class ExporterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_three_formats_registered_in_order(self):
        names = list(available_exporters())
        self.assertEqual(names[:3], ["pdf", "md", "txt"])
        for exporter in available_exporters().values():
            self.assertIsInstance(exporter, Exporter)

    def test_txt_and_md_utf8_roundtrip(self):
        for fmt, ext in (("txt", ".txt"), ("md", ".md")):
            path = export_to_file(MD, str(self.dir / "out"), fmt)
            self.assertTrue(path.endswith(ext))  # 自動補副檔名
            self.assertEqual(Path(path).read_text(encoding="utf-8"), MD)

    def test_existing_extension_not_doubled(self):
        path = export_to_file("內容", str(self.dir / "a.md"), "md")
        self.assertTrue(path.endswith("a.md"))

    def test_missing_folder_raises(self):
        with self.assertRaises(ExportError):
            export_to_file("內容", str(self.dir / "不存在" / "a.txt"), "txt")

    def test_unwritable_path_raises(self):
        # 目標是資料夾而不是檔案 → 無法寫入
        folder = self.dir / "x.txt"
        folder.mkdir()
        with self.assertRaises(ExportError):
            export_to_file("內容", str(folder), "txt")

    def test_pdf_renders_dark_ink_on_white(self):
        """PDF 內的中文是以字形輪廓繪製（Qt 對 .ttc 字型的處理），所以用渲染結果驗證，而不是抽文字。"""
        path = export_to_file(MD, str(self.dir / "doc"), "pdf")
        self.assertTrue(Path(path).read_bytes().startswith(b"%PDF"))
        from PySide6.QtCore import QSize
        from PySide6.QtGui import QColor, QImage, QPainter
        from PySide6.QtPdf import QPdfDocument

        doc = QPdfDocument()
        doc.load(path)
        try:
            self.assertGreaterEqual(doc.pageCount(), 1)
            rendered = doc.render(0, QSize(794, 1123))
            # 渲染結果背景是透明的，要先疊在白紙上，才能判斷「黑字白底」
            img = QImage(rendered.size(), QImage.Format_RGB32)
            img.fill(QColor("white"))
            painter = QPainter(img)
            painter.drawImage(0, 0, rendered)
            painter.end()
            lightness = [QColor(img.pixel(x, y)).lightness()
                         for y in range(60, 500, 2) for x in range(60, 740, 2)]
        finally:
            doc.close()  # Windows 上不關閉會鎖住檔案，暫存資料夾無法刪除
        self.assertLess(min(lightness), 80)  # 有深色文字（不是白底白字）
        self.assertGreater(max(lightness), 240)  # 背景是白色
        ink = sum(1 for v in lightness if v < 128)
        self.assertGreater(ink, 300)  # 確實畫出了足夠多的字，不是空白頁

    def test_pdf_multi_page(self):
        long_text = "\n\n".join(f"第{i}段內容。" + "中文" * 60 for i in range(120))
        path = export_to_file(long_text, str(self.dir / "long"), "pdf")
        from PySide6.QtPdf import QPdfDocument

        doc = QPdfDocument()
        doc.load(path)
        try:
            self.assertGreater(doc.pageCount(), 1)
        finally:
            doc.close()

    def test_suggest_filename(self):
        name = suggest_filename("https://www.example.com/a/b")
        self.assertTrue(name.startswith("example.com_"))
        self.assertTrue(suggest_filename(None).startswith("爬取結果_"))

    def test_preserve_linebreaks(self):
        self.assertEqual(preserve_linebreaks("a\nb\n\nc"), "a  \nb\n\nc")


try:
    from PySide6.QtWidgets import QApplication

    from app.ui.pages import export_page as export_module
    from app.ui.pages.export_page import ExportPage

    HAS_QT = True
except ImportError:
    HAS_QT = False


@unittest.skipUnless(HAS_QT, "未安裝 PySide6")
class ExportPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, picked="", export_func=None):
        calls = []

        def fake_export(content, path, fmt):
            calls.append((content, path, fmt))
            return path

        def fake_picker(parent, default, filters):
            calls.append(("dialog", default, filters))
            return picked

        page = ExportPage(export_func or fake_export, fake_picker)
        page.calls = calls
        return page

    def test_export_disabled_until_text(self):
        page = self.make()
        self.assertFalse(page.export_btn.isEnabled())
        page.load_text("內容")
        self.assertTrue(page.export_btn.isEnabled())
        self.assertEqual(page.chip_chars._value.text(), "2")

    def test_default_format_pdf_and_filter_and_filename(self):
        page = self.make(picked="")
        page.set_first_url("https://www.example.com/")
        page.load_text("內容")
        page.export_btn.click()
        kind, default, filters = page.calls[0]
        self.assertEqual(kind, "dialog")
        self.assertIn("example.com_", default)
        self.assertTrue(default.endswith(".pdf"))
        self.assertIn("*.pdf", filters)

    def test_cancel_dialog_does_not_export(self):
        page = self.make(picked="")
        page.load_text("內容")
        page.export_btn.click()
        self.assertEqual([c[0] for c in page.calls], ["dialog"])

    def test_export_uses_edited_text_and_selected_format(self):
        page = self.make(picked="C:/out/file.md")
        page.load_text("原本")
        page.editor.setPlainText("使用者改過的內容")  # 模擬使用者編輯
        page.format_combo.setCurrentIndex(page.format_combo.findData("md"))
        page.export_btn.click()
        content, path, fmt = page.calls[-1]
        self.assertEqual((content, path, fmt), ("使用者改過的內容", "C:/out/file.md", "md"))
        self.assertIn("已儲存", page.status_label.text())
        self.assertFalse(page.open_folder_btn.isHidden())

    def test_export_error_shown_not_raised(self):
        shown = []
        original = export_module.QMessageBox.warning
        export_module.QMessageBox.warning = lambda *a, **k: shown.append(a[2])

        def boom(content, path, fmt):
            raise ExportError("磁碟已滿")

        try:
            page = self.make(picked="C:/x.txt", export_func=boom)
            page.load_text("內容")
            page.export_btn.click()
        finally:
            export_module.QMessageBox.warning = original
        self.assertEqual(shown, ["磁碟已滿"])
        self.assertIn("匯出失敗", page.status_label.text())

    def test_load_text_asks_before_replacing_user_edits(self):
        page = self.make()
        page.load_text("第一版")
        self.assertFalse(page.has_unsaved_edits())  # 程式載入不算手動修改
        page.editor.setPlainText("我改過")
        page.editor.document().setModified(True)
        original = export_module.QMessageBox.question
        try:
            export_module.QMessageBox.question = lambda *a, **k: export_module.QMessageBox.No
            self.assertFalse(page.load_text("新內容"))
            self.assertEqual(page.current_text(), "我改過")
            export_module.QMessageBox.question = lambda *a, **k: export_module.QMessageBox.Yes
            self.assertTrue(page.load_text("新內容"))
            self.assertEqual(page.current_text(), "新內容")
        finally:
            export_module.QMessageBox.question = original

    def test_preview_renders_markdown(self):
        page = self.make()
        page.load_text("# 大標題\n\n- 項目")
        page.tabs.setCurrentIndex(1)
        self.assertIn("大標題", page.preview.toPlainText())
        self.assertNotIn("# ", page.preview.toPlainText())  # Markdown 符號已被渲染掉


if __name__ == "__main__":
    unittest.main()
