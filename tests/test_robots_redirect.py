"""robots.txt 不可被用來當跳板：導向到其他主機時不能跟隨（防 SSRF）。"""

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.robots import RobotsChecker

hits: list[str] = []  # 「內部服務」收到的請求路徑


class Internal(BaseHTTPRequestHandler):
    def do_GET(self):
        hits.append(self.path)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"User-agent: *\nDisallow: /\n")

    def log_message(self, *args):
        pass


def make_site(internal_port: int, mode: str):
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/robots.txt":
                self.send_response(302)
                if mode == "external":  # 導向到另一個主機名稱（localhost ≠ 127.0.0.1）
                    self.send_header("Location", f"http://localhost:{internal_port}/secret")
                else:  # 同一個網站內的導向
                    self.send_header("Location", "/real-robots.txt")
                self.end_headers()
            elif self.path == "/real-robots.txt":
                body = b"User-agent: *\nDisallow: /private/\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            pass

    return Site


class RobotsRedirectTest(unittest.TestCase):
    def serve(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)  # 後註冊先執行：先 shutdown，再關閉 socket
        self.addCleanup(server.shutdown)
        return server

    def test_cross_host_redirect_is_not_followed(self):
        hits.clear()
        internal = self.serve(Internal)
        site = self.serve(make_site(internal.server_port, "external"))
        checker = RobotsChecker(requests.Session(), "TestBot/1.0", timeout=3)
        # 導向到其他主機被忽略 → 視為沒有 robots.txt（不限制），且內部服務完全沒被打到
        self.assertTrue(checker.can_fetch(f"http://127.0.0.1:{site.server_port}/page"))
        self.assertEqual(hits, [])

    def test_same_site_redirect_is_followed(self):
        site = self.serve(make_site(0, "internal"))
        checker = RobotsChecker(requests.Session(), "TestBot/1.0", timeout=3)
        base = f"http://127.0.0.1:{site.server_port}"
        self.assertFalse(checker.can_fetch(f"{base}/private/x"))  # 規則來自導向後的 robots.txt
        self.assertTrue(checker.can_fetch(f"{base}/public"))


if __name__ == "__main__":
    unittest.main()
