"""robots.txt 檢查：判斷某個網址是否允許被爬取，並讀取 Crawl-delay。

robots.txt 是網站管理者表達「哪些地方不歡迎爬蟲」的公開慣例，遵守它是基本禮貌。
"""

from __future__ import annotations

from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests

from app.core.url_utils import is_same_site

_MAX_ROBOTS_REDIRECTS = 3  # robots.txt 最多跟隨幾次導向（常見情形是 http→https）


class RobotsChecker:
    """依主機快取 robots.txt 規則，同一個網站只會下載一次。"""

    def __init__(self, session: requests.Session, user_agent: str, timeout: float = 10):
        self._session = session
        self._user_agent = user_agent
        self._timeout = timeout
        # 網站來源（協定＋主機）-> 解析器；None 代表「全部禁止」
        self._cache: dict[str, RobotFileParser | None] = {}

    def _download(self, origin: str) -> requests.Response | None:
        """下載 robots.txt；導向只跟隨「同一個網站內」的，回傳 None 代表抓不到。

        不能直接讓 requests 自動跟隨導向：惡意網站可以把 robots.txt 導向到
        內網位址（例如 http://169.254.169.254/），我們就會替它去打內部服務（SSRF）。
        """
        url = f"{origin}/robots.txt"
        try:
            for _ in range(_MAX_ROBOTS_REDIRECTS + 1):
                resp = self._session.get(
                    url,
                    timeout=self._timeout,
                    headers={"User-Agent": self._user_agent},
                    allow_redirects=False,
                )
                if resp.status_code not in (301, 302, 303, 307, 308):
                    return resp
                target = urljoin(url, resp.headers.get("Location", ""))
                if not is_same_site(target, url):
                    return None  # 導向到其他網站：不理會，視同抓不到
                url = target
        except requests.RequestException:
            return None
        return None  # 導向次數過多

    def _load(self, origin: str) -> RobotFileParser | None:
        """下載並解析某個網站的 robots.txt。回傳 None 代表整站禁止爬取。"""
        parser = RobotFileParser()
        resp = self._download(origin)
        if resp is None:
            # 抓不到 robots.txt（網路問題等）時採寬鬆處理：視為沒有限制
            parser.parse([])
            return parser

        if resp.status_code in (401, 403):
            # 依通用慣例：要求授權或禁止存取 robots.txt，代表網站不歡迎爬蟲
            return None
        if resp.status_code != 200:
            # 404 等：網站沒有設定限制
            parser.parse([])
            return parser

        parser.parse(resp.text.splitlines())
        return parser

    def _get(self, url: str) -> RobotFileParser | None:
        """取得該網址所屬網站的規則（沒快取才下載）。"""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._cache:
            self._cache[origin] = self._load(origin)
        return self._cache[origin]

    def can_fetch(self, url: str) -> bool:
        """這個網址是否允許爬取。"""
        parser = self._get(url)
        if parser is None:
            return False  # 整站禁止
        return parser.can_fetch(self._user_agent, url)

    def crawl_delay(self, url: str) -> float | None:
        """網站要求的請求間隔（秒），沒有設定則回傳 None。"""
        parser = self._get(url)
        if parser is None:
            return None
        delay = parser.crawl_delay(self._user_agent)
        return float(delay) if delay is not None else None
