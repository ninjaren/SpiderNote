"""Playwright 抓取器實測：用本機假網站驗證動態渲染、內網請求攔截與爬蟲備援。

需要安裝 Playwright 與 Chromium（pip install playwright；playwright install chromium），
沒安裝時整個檔案自動跳過。
"""

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.errors import FetchError
from app.core.interfaces import FetchPolicy
from app.core.models import CrawlConfig
from app.core.registry import fetchers
from app.plugins import load_builtin_plugins
from app.services.crawler import Crawler

try:
    import playwright  # noqa: F401
except ImportError:
    raise unittest.SkipTest("未安裝 Playwright")

hits: list[str] = []  # 模擬的「內部服務」收到的請求


class SecretHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        hits.append(self.path)
        body = b"INTERNAL"
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def start(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class PlaywrightTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_builtin_plugins()
        cls.secret = start(SecretHandler)
        secret_port = cls.secret.server_port

        # 文字用 join 拼出來，讓原始碼中不含完整字串：只有 JavaScript 真的執行後，畫面上才會出現
        class Site(BaseHTTPRequestHandler):
            def do_GET(self):
                pages = {
                    "/": f"""<html><head><title>動態首頁</title></head><body><div id=a></div>
                      <a href="/sub">子頁</a><script>
                      document.getElementById('a').textContent=['動態','內容'].join('').repeat(30);
                      fetch('http://127.0.0.1:{secret_port}/secret').then(()=>document.body.append(['LE','AK'].join(''))).catch(()=>document.body.append(['BLO','CKED'].join('')));
                      </script></body></html>""",
                    "/sub": "<html><head><title>子頁</title></head><body><p id=p></p><script>document.getElementById('p').textContent=['子頁','內容'].join('').repeat(30)</script></body></html>",
                    "/redir": None,
                }
                if self.path == "/old":  # 正常的同網站導向
                    self.send_response(302)
                    self.send_header("Location", "/sub")
                    self.end_headers()
                    return
                if self.path == "/redir":  # 會導向到被禁止的位址
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{secret_port}/secret")
                    self.end_headers()
                    return
                html = pages.get(self.path)
                if html is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                data = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        cls.site = start(Site)
        cls.base = f"http://127.0.0.1:{cls.site.server_port}"
        cls.secret_port = secret_port

    @classmethod
    def tearDownClass(cls):
        cls.site.shutdown()
        cls.secret.shutdown()

    def setUp(self):
        hits.clear()
        # 規則包：只有「內部服務」連接埠被視為不安全（模擬 SSRF 檢查）
        self.policy = FetchPolicy(
            check_navigation=self._check_navigation,
            wait_turn=lambda url: None,
            is_safe=lambda url: f":{self.secret_port}" not in url,
            timeout=20,
            max_bytes=5_000_000,
            user_agent="PwTest/1.0",
        )
        self.fetcher = fetchers.create("playwright")
        self.addCleanup(self.fetcher.close)

    def _check_navigation(self, url):
        if f":{self.secret_port}" in url:
            raise FetchError("不允許存取內部位址")

    def fetch_or_skip(self, url):
        try:
            return self.fetcher.fetch(url, self.policy)
        except FetchError as e:
            if e.fatal:
                self.skipTest(f"瀏覽器無法使用：{e}")
            raise

    def test_renders_javascript_content(self):
        res = self.fetch_or_skip(self.base + "/")
        self.assertIn("動態內容" * 30, res.content)

    def test_page_javascript_cannot_reach_blocked_address(self):
        res = self.fetch_or_skip(self.base + "/")
        self.assertIn("BLOCKED", res.content)  # 頁面的 fetch 被攔截而失敗
        self.assertNotIn("LEAK", res.content)
        self.assertEqual(hits, [])  # 內部服務完全沒收到請求

    def test_redirect_to_blocked_address_rejected(self):
        with self.assertRaises(FetchError):
            self.fetcher.fetch(self.base + "/redir", self.policy)
        self.assertEqual(hits, [])

    def test_normal_same_site_redirect_still_followed(self):
        res = self.fetch_or_skip(self.base + "/old")
        self.assertTrue(res.final_url.endswith("/sub"))
        self.assertIn("子頁內容" * 30, res.content)

    def test_crawler_falls_back_to_browser_for_js_pages(self):
        config = CrawlConfig(max_depth=1, delay=0, allow_private=True, respect_robots=False,
                             js_fallback="playwright")
        messages = []
        result = Crawler(config, on_progress=messages.append).crawl(self.base + "/")
        if any("備援抓取器失敗" in m for m in messages):
            self.skipTest("瀏覽器無法使用")
        titles = {p.title: p.text for p in result.pages}
        self.assertIn("子頁內容" * 30, titles.get("子頁", ""))
        self.assertIn("動態內容" * 30, titles.get("動態首頁", ""))
        self.assertTrue(any("備援" in m for m in messages))

    def test_static_fetcher_cannot_see_js_content(self):
        """對照組：沒有備援時，只能拿到幾乎空白的頁面。"""
        config = CrawlConfig(max_depth=0, delay=0, allow_private=True, respect_robots=False, js_fallback=None)
        result = Crawler(config).crawl(self.base + "/")
        self.assertNotIn("動態內容", result.pages[0].text)


if __name__ == "__main__":
    unittest.main()
