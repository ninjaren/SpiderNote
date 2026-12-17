"""超連結擷取與顯示測試。"""

import csv
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.models import CrawledPage, LinkInfo
from app.plugins import load_builtin_plugins
from app.plugins.extractors.bs4_extractor import Bs4Extractor
from app.services.formatting import format_links, format_pages, links_to_csv

HTML = """<html><title>T</title><body><nav><a href="/menu">選單</a></nav><main>
<p>內文 <a href="/a">  文章
  A </a></p>
<a href="/img"><img src="x.png" alt="圖片說明"></a>
<a href="/a">重複的 A</a>
<a href="/img">圖片連結的文字</a>
<a href="https://other.org/x?utm_source=z">外部</a>
<a href="mailto:a@b.c">信</a><a href="javascript:void(0)">js</a><a href="#top">錨點</a>
</main></body></html>"""


class ExtractLinksTest(unittest.TestCase):
    def setUp(self):
        load_builtin_plugins()
        self.page = Bs4Extractor().extract(HTML, "https://site.com/")

    def test_text_and_url(self):
        items = {l.url: l.text for l in self.page.link_items}
        self.assertEqual(items["https://site.com/menu"], "選單")  # 導覽列的連結也要列出
        self.assertEqual(items["https://site.com/a"], "文章 A")  # 空白與換行被壓縮
        self.assertEqual(items["https://other.org/x"], "外部")  # 追蹤參數去除

    def test_image_link_uses_alt(self):
        items = {l.url: l.text for l in self.page.link_items}
        self.assertEqual(items["https://site.com/img"], "圖片說明")

    def test_deduplicated_and_non_http_dropped(self):
        urls = [l.url for l in self.page.link_items]
        self.assertEqual(len(urls), len(set(urls)))
        self.assertFalse(any(u.startswith(("mailto", "javascript")) for u in urls))
        self.assertEqual([l.url for l in self.page.link_items], self.page.links)

    def test_links_not_mixed_into_text(self):
        self.assertNotIn("https://", self.page.text)
        pages = [CrawledPage("https://site.com/", 0, "T", self.page.text, self.page.link_items)]
        self.assertNotIn("other.org", format_pages(pages))


class FormatLinksTest(unittest.TestCase):
    def setUp(self):
        self.pages = [CrawledPage(
            "https://site.com/", 0, "首頁", "x",
            [LinkInfo("內部", "https://www.site.com/a"), LinkInfo("", "https://other.org/")])]

    def test_text_list(self):
        out = format_links(self.pages)
        self.assertIn("[站內] 內部 → https://www.site.com/a", out)
        self.assertIn("[站外] （無文字） → https://other.org/", out)

    def test_csv_roundtrip(self):
        rows = list(csv.reader(io.StringIO(links_to_csv(self.pages))))
        self.assertEqual(rows[0], ["所在頁面", "連結文字", "連結網址", "範圍"])
        self.assertEqual(rows[1], ["https://site.com/", "內部", "https://www.site.com/a", "站內"])
        self.assertEqual(len(rows), 3)


class LinksUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_link_tab_follows_selected_page(self):
        from app.ui.pages.crawl_page import CrawlPage
        page = CrawlPage()
        page._reset_results()
        page._on_page(CrawledPage("https://site.com/", 0, "首頁", "t", [
            LinkInfo("A", "https://site.com/a"), LinkInfo("外", "https://other.org/")]))
        page._on_page(CrawledPage("https://site.com/b", 1, "B", "t", []))
        self.assertEqual(page.link_table.rowCount(), 2)  # 第一頁自動選取
        self.assertEqual(page.link_table.item(1, 2).text(), "站外")
        self.assertIn("2", page.preview_tabs.tabText(1))
        self.assertTrue(page.export_links_btn.isEnabled())
        page.table.selectRow(1)
        self.assertEqual(page.link_table.rowCount(), 0)


if __name__ == "__main__":
    unittest.main()
