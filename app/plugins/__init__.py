"""插件層：各擴充點的具體實作。

規則：
- 每個插件放在對應子資料夾的一個檔案，並用 app.core.registry 登記名稱
- 插件之間不可互相 import
- 新增插件只要新增檔案，load_builtin_plugins() 會自動發現並載入
"""

from __future__ import annotations

import importlib
import pkgutil

# 載入失敗的插件：(模組名稱, 錯誤訊息)。介面可顯示給使用者，而不是讓整個程式崩潰
load_errors: list[tuple[str, str]] = []
_loaded = False


def load_builtin_plugins() -> None:
    """匯入 app.plugins 底下所有模組，讓它們執行登記動作。可重複呼叫，只會做一次。"""
    global _loaded
    if _loaded:
        return
    _loaded = True
    # walk_packages 會遞迴列出所有子套件與模組；匯入模組時，裡面的 @register 裝飾器就會執行登記。
    # 打包成 exe 時 pkgutil 掃不到檔案，所以 build_exe.ps1 用 --collect-submodules 強制收進來
    for info in pkgutil.walk_packages(__path__, prefix=f"{__name__}."):
        try:
            importlib.import_module(info.name)
        except Exception as e:  # 單一插件壞掉不應影響其他插件
            load_errors.append((info.name, f"{type(e).__name__}: {e}"))
