"""範圍限制測試：路徑前綴、包含／排除規則（大型網站只爬某一區塊）。"""

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.models import CrawlConfig
from app.core.url_utils import is_under_path, matches_pattern, scope_prefix
from app.services.crawler import Crawler

_HOME = (
    "<html><title>首頁</title><body><p>首頁內容 " + "文字" * 50 + "</p>"
    "<a href='/docs/'>文件</a><a href='/blog/post1'>部落格</a><a href='/shop/item'>商店</a>"
    "</body></html>"
)
_DOCS = (
    "<html><title>文件</title><body><p>文件首頁 " + "文字" * 50 + "</p>"
    "<a href='/docs/intro'>簡介</a><a href='/docs/login'>登入</a>"
    "<a href='/docs/api/list?page=2'>API</a><a href='/docs/jump'>跳出</a>"
    "<a href='/documents/other'>相似路徑</a><a href='/blog/post1'>部落格</a></body></html>"
)


def _simple(title):
    return f"<html><title>{title}</title><body><p>{title} " + "文字" * 50 + "</p></body></html>"


PAGES = {
    "/": _HOME,
    "/docs/": _DOCS,
    "/docs/intro": _simple("簡介"),
    "/docs/login": _simple("登入"),
    "/docs/api/list": _simple("API"),
    "/documents/other": _simple("相似路徑"),
    "/blog/post1": _simple("部落格"),
    "/shop/item": _simple("商店"),
    "/shop/special": _simple("導向目標"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/docs/jump":  # 範圍內的連結，但導向到範圍外
            self.send_response(302)
            self.send_header("Location", "/shop/special")
            self.end_headers()
            return
        body = PAGES.get(path)
        if body is None:
            self.send_response(404 if path != "/robots.txt" else 404)
            self.end_headers()
            return
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class UrlScopeHelpersTest(unittest.TestCase):
    def test_scope_prefix(self):
        self.assertIsNone(scope_prefix("https://a.com/"))
        self.assertEqual(scope_prefix("https://a.com/docs/"), "/docs")
        self.assertEqual(scope_prefix("https://a.com/docs/guide"), "/docs/guide")
        self.assertEqual(scope_prefix("https://a.com/docs/index.html"), "/docs")  # 像檔名就取上一層
        self.assertIsNone(scope_prefix("https://a.com/index.html"))

    def test_is_under_path_uses_segment_boundary(self):
        self.assertTrue(is_under_path("https://a.com/docs/x", "/docs"))
        self.assertTrue(is_under_path("https://a.com/docs", "/docs"))
        self.assertTrue(is_under_path("https://a.com/docs/", "/docs"))
        self.assertFalse(is_under_path("https://a.com/documents/x", "/docs"))  # 不可只比字串開頭
        self.assertTrue(is_under_path("https://a.com/anything", None))

    def test_matches_pattern(self):
        self.assertTrue(matches_pattern("https://a.com/a/login", "/login"))  # 無萬用字元：包含
        self.assertTrue(matches_pattern("https://a.com/x?page=2", "?page="))  # 參數也可比對
        self.assertTrue(matches_pattern("https://a.com/en/blog/p", "*/blog/*"))
        self.assertFalse(matches_pattern("https://a.com/shop", "*/blog/*"))


class CrawlScopeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def crawl(self, start="/docs/", **kwargs):
        config = CrawlConfig(delay=0, allow_private=True, js_fallback=None, max_depth=3, **kwargs)
        result = Crawler(config).crawl(self.base + start)
        paths = {p.url.replace(self.base, "") for p in result.pages}
        return paths, result

    def test_stays_under_start_path(self):
        paths, _ = self.crawl()
        self.assertIn("/docs/", paths)
        self.assertIn("/docs/intro", paths)
        self.assertNotIn("/blog/post1", paths)
        self.assertNotIn("/documents/other", paths)  # 路徑段邊界：/docs 不含 /documents

    def test_whole_site_when_disabled(self):
        paths, _ = self.crawl(stay_in_path=False)
        self.assertIn("/blog/post1", paths)
        self.assertIn("/documents/other", paths)

    def test_root_start_is_unrestricted(self):
        paths, _ = self.crawl(start="/")
        self.assertIn("/docs/", paths)
        self.assertIn("/shop/item", paths)

    def test_exclude(self):
        paths, _ = self.crawl(exclude=["/login", "?page="])
        self.assertIn("/docs/intro", paths)
        self.assertNotIn("/docs/login", paths)
        self.assertNotIn("/docs/api/list", paths)

    def test_include(self):
        paths, _ = self.crawl(stay_in_path=False, include=["/blog/"])
        self.assertIn("/docs/", paths)  # 起始頁一定會爬
        self.assertIn("/blog/post1", paths)
        self.assertNotIn("/docs/intro", paths)
        self.assertNotIn("/shop/item", paths)

    def test_redirect_out_of_scope_skipped(self):
        paths, result = self.crawl()
        self.assertNotIn("/shop/special", paths)
        self.assertTrue(any("範圍之外" in e.reason for e in result.errors))


class CrawlPageScopeUiTest(unittest.TestCase):
    """介面欄位要正確轉成 CrawlConfig。"""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_fields_become_config(self):
        from app.ui.pages.crawl_page import CrawlPage
        page = CrawlPage()
        cfg = page._read_config()
        self.assertTrue(cfg.stay_in_path)  # 預設只爬所在路徑
        self.assertEqual((cfg.include, cfg.exclude), ([], []))

        page.path_check.setChecked(False)
        page.include_edit.setText("/products/， */blog/* ,")
        page.exclude_edit.setText("/login")
        cfg = page._read_config()
        self.assertFalse(cfg.stay_in_path)
        self.assertEqual(cfg.include, ["/products/", "*/blog/*"])  # 全形逗號與空項目都處理
        self.assertEqual(cfg.exclude, ["/login"])


if __name__ == "__main__":
    unittest.main()
