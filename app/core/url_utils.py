"""網址處理工具：正規化、同網域判斷、安全檢查（防 SSRF）。

這個模組不做任何網路請求（除了 DNS 解析），專門負責「這個網址能不能爬」的判斷。
"""

from __future__ import annotations

import ipaddress
import socket
from fnmatch import fnmatchcase
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

# 追蹤用的參數，與頁面內容無關，去掉後可避免同一頁被重複爬取
_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"}

# 明顯不是 HTML 的副檔名，直接略過，不浪費請求
SKIP_EXTENSIONS = {
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".zip", ".rar", ".7z", ".gz", ".tar", ".exe", ".msi", ".dmg", ".apk",
    ".mp3", ".mp4", ".avi", ".mov", ".wmv", ".flv", ".wav",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".css", ".js", ".json", ".xml", ".woff", ".woff2", ".ttf", ".eot",
}


def normalize_url(url: str, base: str | None = None) -> str | None:
    """把網址整理成統一格式，方便去重。

    - 若提供 base，會把相對網址轉成絕對網址
    - 只接受 http / https，其他（mailto、javascript、tel…）回傳 None
    - 移除 #片段、帳號密碼、預設連接埠、追蹤參數
    """
    if base:
        url = urljoin(base, url)
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        # 網址格式錯誤（例如連接埠不是數字）
        return None

    if parts.scheme.lower() not in ("http", "https") or not host:
        return None

    scheme = parts.scheme.lower()
    host = host.lower()
    if ":" in host:  # IPv6 位址要加中括號
        host = f"[{host}]"

    # 只有在非預設連接埠時才保留連接埠
    default_port = 443 if scheme == "https" else 80
    netloc = host if port in (None, default_port) else f"{host}:{port}"

    path = parts.path or "/"

    # 過濾追蹤參數，保留其餘參數
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS
        and not k.lower().startswith(_TRACKING_PARAM_PREFIXES)
    ]
    query = urlencode(query_pairs)

    # fragment 一律丟掉
    return urlunsplit((scheme, netloc, path, query, ""))


def has_skipped_extension(url: str) -> bool:
    """網址路徑是否以不需要爬取的副檔名結尾（圖片、壓縮檔等）。"""
    path = urlsplit(url).path.lower()
    dot = path.rfind(".")  # 取最後一個「.」之後的部分當副檔名（/a.b/c 這種資料夾含點的情況見下方）
    # 註：/v1.2/page 的最後一個點在資料夾名稱裡，得到 ".2/page"，不在清單內，不會被誤判
    return dot != -1 and path[dot:] in SKIP_EXTENSIONS


def _strip_www(host: str) -> str:
    """去掉開頭的 www.，讓 example.com 與 www.example.com 視為同一個網站。"""
    return host[4:] if host.startswith("www.") else host


def is_same_site(url_a: str, url_b: str) -> bool:
    """兩個網址是否屬於同一個網站（主機名稱相同，忽略開頭的 www.）。"""
    host_a = urlsplit(url_a).hostname or ""
    host_b = urlsplit(url_b).hostname or ""
    return _strip_www(host_a.lower()) == _strip_www(host_b.lower())


def scope_prefix(start_url: str) -> str | None:
    """由起始網址推出「只爬這個路徑底下」的路徑前綴；起始網址在網站根目錄時回傳 None（不限制）。

    例：/docs/guide/ → /docs/guide；/docs/index.html（看起來是檔案）→ 取上一層 /docs。
    """
    path = urlsplit(start_url).path
    if not path.endswith("/"):
        last = path.rsplit("/", 1)[-1]
        if "." in last:  # 最後一段像檔名，範圍改為它所在的資料夾
            path = path.rsplit("/", 1)[0]
    path = path.rstrip("/")
    return path or None


def is_under_path(url: str, prefix: str | None) -> bool:
    """網址路徑是否在 prefix 底下（以路徑段為界：/doc 不會誤含 /docs）。"""
    if not prefix:
        return True
    path = urlsplit(url).path.rstrip("/")  # 去掉結尾斜線，/docs/ 與 /docs 視為同一處
    # 補上 "/" 再比對開頭，才不會把 /documents 誤判成在 /docs 底下
    return path == prefix or path.startswith(prefix + "/")


def matches_pattern(url: str, pattern: str) -> bool:
    """網址（路徑＋參數）是否符合規則。

    規則含 * 時當作萬用字元比對（例如 */products/*）；否則視為「網址包含此文字」。
    只有 * 是萬用字元，? 就是網址參數的問號，不特殊處理。
    """
    parts = urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    if "*" in pattern:
        # 其他字元（? [ ]）先跳脫成字面意義，再用 fnmatch 處理 *
        literal = pattern.replace("[", "[[]").replace("?", "[?]")
        return fnmatchcase(target, literal)
    return pattern in target


def is_safe_url(url: str, allow_private: bool = False) -> tuple[bool, str]:
    """檢查網址是否安全，避免程式被拿去存取內網（SSRF）。

    會解析網址的 DNS，只要有任何一個 IP 屬於私有、本機、保留位址就拒絕。
    allow_private=True 僅供自動化測試使用（測試要連本機伺服器），
    一般使用者介面不提供此選項。

    回傳 (是否安全, 原因說明)。
    """
    if allow_private:
        return True, "略過安全檢查（測試模式）"

    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return False, "網址格式錯誤"

    if parts.scheme.lower() not in ("http", "https"):
        return False, "只允許 http 或 https"
    if not host:
        return False, "網址缺少主機名稱"

    try:
        infos = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror:
        return False, f"無法解析網域：{host}"

    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        # IPv4 映射的 IPv6（::ffff:127.0.0.1）要還原成 IPv4 再判斷
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        # is_global 為 False 代表私有、本機、連結本地、保留等位址
        if not ip.is_global or ip.is_multicast:
            return False, f"不允許存取內部或保留位址：{ip}"

    return True, "OK"
