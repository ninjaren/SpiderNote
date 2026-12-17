"""M1 爬蟲核心測試：用本機假伺服器驗證爬取、限制與安全檢查。

執行：python -m unittest discover -s tests -v
"""

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 讓測試能 import 專案根目錄的 app 套件
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.models import CrawlConfig
from app.core.url_utils import is_safe_url, normalize_url
from app.services.crawler import Crawler

# 假網站內容：路徑 -> (Content-Type, 內容)
PAGES = {
    "/": ("text/html; charset=utf-8", """<html><head><title>首頁</title></head><body>
        <nav><a href="/a">A 頁</a></nav>
        <main><p>歡迎來到首頁</p><a href="/b?utm_source=x">B 頁</a>
        <a href="https://other.example.org/">外站</a>
        <a href="/file.pdf">PDF</a><a href="/private/x">私人</a>
        <a href="/redirect-out">導向外站</a><a href="/big">大頁</a></main>
        <script>var secret = 1;</script></body></html>"""),
    "/a": ("text/html; charset=utf-8", "<html><title>A</title><body><p>內容 A</p><a href='/c'>C</a></body></html>"),
    "/b": ("text/html; charset=utf-8", "<html><title>B</title><body><p>內容 B</p><a href='/'>回首頁</a></body></html>"),
    "/c": ("text/html; charset=utf-8", "<html><title>C</title><body><p>內容 C</p><a href='/d'>D</a></body></html>"),
    "/d": ("text/html; charset=utf-8", "<html><title>D</title><body><p>內容 D</p></body></html>"),
    "/private/x": ("text/html", "<html><body>不該被爬到</body></html>"),
    "/big": ("text/html", "<html><body>" + "x" * 3000 + "</body></html>"),
    "/robots.txt": ("text/plain", "User-agent: *\nDisallow: /private/\n"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/redirect-out":
            self.send_response(302)
            self.send_header("Location", "https://other.example.org/")
            self.end_headers()
            return
        if path in PAGES:
            ctype, body = PAGES[path]
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):  # 不要在測試輸出中印伺服器日誌
        pass


class CrawlerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def crawl(self, **kwargs):
        # 關閉動態網頁備援，這裡只測靜態爬取
        config = CrawlConfig(delay=0, allow_private=True, js_fallback=None, **kwargs)
        return Crawler(config).crawl(self.base + "/")

    def test_crawls_subpages_and_extracts_text(self):
        result = self.crawl(max_depth=1)
        urls = {p.url.replace(self.base, "") for p in result.pages}
        # 深度 1：首頁 + A + B（utm 參數被去除）
        self.assertIn("/", urls)
        self.assertIn("/a", urls)
        self.assertIn("/b", urls)
        self.assertNotIn("/c", urls)  # 深度 2，不應被爬
        home = next(p for p in result.pages if p.url.endswith("/"))
        self.assertEqual(home.title, "首頁")
        self.assertIn("歡迎來到首頁", home.text)
        self.assertNotIn("secret", home.text)  # script 內容要被移除

    def test_depth_limit(self):
        urls = {p.url.replace(self.base, "") for p in self.crawl(max_depth=3).pages}
        self.assertIn("/d", urls)
        urls = {p.url.replace(self.base, "") for p in self.crawl(max_depth=2).pages}
        self.assertNotIn("/d", urls)

    def test_max_pages(self):
        self.assertEqual(len(self.crawl(max_pages=2).pages), 2)

    def test_robots_and_external_and_pdf_skipped(self):
        result = self.crawl(max_depth=1)
        urls = " ".join(p.url for p in result.pages)
        self.assertNotIn("/private/", urls)
        self.assertNotIn("other.example.org", urls)
        self.assertNotIn(".pdf", urls)

    def test_redirect_to_other_site_blocked(self):
        result = self.crawl(max_depth=1)
        self.assertTrue(any("導向到其他網站" in e.reason for e in result.errors))

    def test_size_limit(self):
        result = self.crawl(max_depth=1, max_bytes=1000)
        self.assertTrue(any("大小上限" in e.reason for e in result.errors))

    def test_no_duplicate_pages(self):
        urls = [p.url for p in self.crawl(max_depth=3).pages]
        self.assertEqual(len(urls), len(set(urls)))

    def test_stop(self):
        crawler = Crawler(CrawlConfig(delay=0, allow_private=True, js_fallback=None),
                          on_progress=lambda m: crawler.stop())
        result = crawler.crawl(self.base + "/")
        self.assertTrue(result.stopped)


class UrlSafetyTest(unittest.TestCase):
    def test_blocks_private_addresses(self):
        for url in ("http://127.0.0.1/", "http://localhost/", "http://192.168.1.1/",
                    "http://10.0.0.5/", "http://169.254.169.254/", "http://[::1]/"):
            self.assertFalse(is_safe_url(url)[0], url)

    def test_blocks_bad_scheme(self):
        self.assertFalse(is_safe_url("file:///etc/passwd")[0])
        self.assertFalse(is_safe_url("ftp://example.com/")[0])

    def test_normalize(self):
        self.assertEqual(normalize_url("HTTP://Example.COM:80/a?utm_x=1&k=v#frag"),
                         "http://example.com/a?k=v")
        self.assertIsNone(normalize_url("javascript:void(0)"))
        self.assertIsNone(normalize_url("mailto:a@b.c"))
        self.assertEqual(normalize_url("/x", base="https://a.com/y/"), "https://a.com/x")


if __name__ == "__main__":
    unittest.main()
