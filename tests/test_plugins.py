"""模組化測試：註冊表、插件自動載入，以及用假插件驗證爬蟲服務（不需網路）。

執行：python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.errors import FetchError, PluginNotFoundError
from app.core.interfaces import Exporter, Extractor, Fetcher, LLMProvider
from app.core.models import CrawlConfig, FetchResult
from app.core.registry import Registry, extractors, fetchers
from app.plugins import load_builtin_plugins
from app.services.crawler import Crawler


class FakeFetcher:
    """假抓取器：從字典回傳預先準備好的網頁，並記錄被呼叫的網址。"""

    def __init__(self, pages: dict[str, str] | None = None, error: FetchError | None = None):
        self.pages = pages or {}
        self.error = error
        self.calls: list[str] = []
        self.closed = False

    def fetch(self, url, policy):
        self.calls.append(url)
        if self.error:
            raise self.error
        if url not in self.pages:
            raise FetchError("HTTP 404")
        return FetchResult(url, self.pages[url])

    def close(self):
        self.closed = True


def make_crawler(**kwargs):
    # 假網站網域無法解析 DNS，因此開啟 allow_private；也不連網抓 robots.txt
    config = CrawlConfig(delay=0, allow_private=True, respect_robots=False, js_fallback=None)
    for key, value in kwargs.pop("config", {}).items():
        setattr(config, key, value)
    return Crawler(config, **kwargs)


BASE = "http://fake.test"
LONG = "這是一段足夠長的內容。" * 20  # 超過 min_text_chars


class RegistryTest(unittest.TestCase):
    def test_register_and_create(self):
        reg = Registry("測試")

        @reg.register("a")
        class A:
            def __init__(self, x=1):
                self.x = x

        self.assertIn("a", reg)
        self.assertEqual(reg.create("a", x=5).x, 5)
        self.assertEqual(reg.names(), ["a"])

    def test_duplicate_name_rejected(self):
        reg = Registry("測試")
        reg.register("a")(lambda: 1)
        with self.assertRaises(ValueError):
            reg.register("a")(lambda: 2)

    def test_unknown_name_lists_available(self):
        reg = Registry("測試")
        reg.register("a")(lambda: 1)
        with self.assertRaises(PluginNotFoundError) as ctx:
            reg.create("zzz")
        self.assertIn("a", str(ctx.exception))


class BuiltinPluginTest(unittest.TestCase):
    def test_builtin_plugins_registered(self):
        load_builtin_plugins()
        self.assertIn("requests", fetchers)
        self.assertIn("playwright", fetchers)
        self.assertIn("bs4", extractors)

    def test_builtin_plugins_follow_interfaces(self):
        load_builtin_plugins()
        self.assertIsInstance(fetchers.create("requests"), Fetcher)
        self.assertIsInstance(fetchers.create("playwright"), Fetcher)
        self.assertIsInstance(extractors.create("bs4"), Extractor)

    def test_unused_interfaces_importable(self):
        # LLMProvider / Exporter 尚無實作，但介面必須可被引用
        self.assertTrue(LLMProvider and Exporter)

    def test_playwright_missing_is_fatal_error(self):
        try:
            import playwright  # noqa: F401
            self.skipTest("已安裝 Playwright")
        except ImportError:
            pass
        fetcher = fetchers.create("playwright")
        crawler = make_crawler(fetcher=FakeFetcher())
        policy = crawler._make_policy(BASE)  # 取得一份可用的規則包
        with self.assertRaises(FetchError) as ctx:
            fetcher.fetch(BASE + "/", policy)
        self.assertTrue(ctx.exception.fatal)


class CrawlerWithFakesTest(unittest.TestCase):
    def test_uses_injected_fetcher_without_network(self):
        fake = FakeFetcher({
            BASE + "/": f"<html><title>首頁</title><body><p>{LONG}</p><a href='/a'>A</a></body></html>",
            BASE + "/a": f"<html><title>A</title><body><p>{LONG}</p></body></html>",
        })
        result = make_crawler(fetcher=fake).crawl(BASE + "/")
        self.assertEqual([p.title for p in result.pages], ["首頁", "A"])
        self.assertTrue(fake.closed)  # 爬完要釋放抓取器

    def test_fetcher_closed_even_on_error(self):
        fake = FakeFetcher(error=FetchError("壞掉了"))
        result = make_crawler(fetcher=fake).crawl(BASE + "/")
        self.assertEqual(result.errors[0].reason, "壞掉了")
        self.assertTrue(fake.closed)

    def test_unknown_fetcher_name_reported(self):
        result = make_crawler(config={"fetcher": "不存在"}).crawl(BASE + "/")
        self.assertTrue(result.errors and "找不到" in result.errors[0].reason)

    def test_fallback_used_when_text_too_short(self):
        primary = FakeFetcher({BASE + "/": "<html><title>T</title><body><div id=app></div></body></html>"})
        fallback = FakeFetcher({BASE + "/": f"<html><title>T</title><body><p>{LONG}</p></body></html>"})
        result = make_crawler(fetcher=primary, fallback_fetcher=fallback).crawl(BASE + "/")
        self.assertEqual(fallback.calls, [BASE + "/"])
        self.assertIn("足夠長", result.pages[0].text)

    def test_fallback_not_called_when_text_enough(self):
        primary = FakeFetcher({BASE + "/": f"<html><body><p>{LONG}</p></body></html>"})
        fallback = FakeFetcher()
        make_crawler(fetcher=primary, fallback_fetcher=fallback).crawl(BASE + "/")
        self.assertEqual(fallback.calls, [])

    def test_fatal_fallback_disabled_after_first_failure(self):
        shell = "<html><body><div id=app></div></body></html>"
        primary = FakeFetcher({
            BASE + "/": f"<html><body>{shell}<a href='/a'>A</a><a href='/b'>B</a></body></html>",
            BASE + "/a": shell,
            BASE + "/b": shell,
        })
        fallback = FakeFetcher(error=FetchError("未安裝", fatal=True))
        result = make_crawler(fetcher=primary, fallback_fetcher=fallback).crawl(BASE + "/")
        self.assertEqual(len(fallback.calls), 1)  # 只嘗試一次就停用
        self.assertEqual(len(result.pages), 3)  # 主要結果仍保留


if __name__ == "__main__":
    unittest.main()
