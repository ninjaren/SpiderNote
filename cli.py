"""命令列入口（M1）：輸入網址，爬取整個網站的文字並輸出。

範例：
    python cli.py https://example.com --depth 2 --max-pages 20 -o output.txt
"""

from __future__ import annotations

import argparse
import sys

from app.core.models import CrawlConfig
from app.services.crawler import Crawler
from app.services.formatting import format_links, format_pages


def main() -> int:
    # Windows 主控台預設編碼可能無法顯示中文，強制改成 UTF-8
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="網站文字爬蟲（M1 命令列版）")
    parser.add_argument("url", help="起始網址")
    parser.add_argument("--depth", type=int, default=2, help="最大深度（預設 2）")
    parser.add_argument("--max-pages", type=int, default=50, help="最多頁數（預設 50）")
    parser.add_argument("--delay", type=float, default=1.0, help="請求間隔秒數（預設 1.0）")
    parser.add_argument("--fetcher", default="requests", help="抓取器名稱（預設 requests）")
    parser.add_argument("--no-js-fallback", action="store_true",
                        help="停用動態網頁備援（文字過少時改用 Playwright）")
    parser.add_argument("--whole-site", action="store_true",
                        help="不限制路徑，爬整個網站（預設只爬起始網址所在路徑底下）")
    parser.add_argument("--include", action="append", default=[], metavar="規則",
                        help="只爬網址符合的頁面，可重複指定；含 * 為萬用字元，否則為「包含此文字」")
    parser.add_argument("--exclude", action="append", default=[], metavar="規則",
                        help="排除網址符合的頁面，可重複指定")
    parser.add_argument("--links", action="store_true", help="輸出最後附上各頁的超連結清單")
    parser.add_argument("-o", "--output", help="輸出檔案（預設印到螢幕）")
    args = parser.parse_args()

    config = CrawlConfig(
        max_depth=args.depth,
        max_pages=args.max_pages,
        delay=args.delay,
        fetcher=args.fetcher,
        js_fallback=None if args.no_js_fallback else "playwright",
        stay_in_path=not args.whole_site,
        include=args.include,
        exclude=args.exclude,
    )
    # 進度訊息印到 stderr，避免混進輸出的正文（這樣用 > 重新導向存檔時，檔案裡只有內容）
    crawler = Crawler(config, on_progress=lambda msg: print(msg, file=sys.stderr))

    try:
        result = crawler.crawl(args.url)
    except KeyboardInterrupt:
        # Ctrl+C 時優雅結束
        print("已中斷", file=sys.stderr)
        return 130

    text = format_pages(result.pages)
    if args.links:
        text += "\n\n" + "=" * 60 + "\n超連結清單\n" + "=" * 60 + "\n" + format_links(result.pages)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"已寫入 {args.output}（{len(result.pages)} 頁）", file=sys.stderr)
    else:
        print(text)

    for err in result.errors:
        print(f"[失敗] {err.url} — {err.reason}", file=sys.stderr)
    # 結束碼：有爬到任何頁面為 0，一頁都沒有為 1（方便在批次檔或排程中判斷成敗）
    return 0 if result.pages else 1


if __name__ == "__main__":
    sys.exit(main())
