"""共用的例外類別。"""

from __future__ import annotations


class FetchError(Exception):
    """抓取網頁失敗，訊息會直接顯示給使用者。

    fatal=True 代表「環境問題」（例如沒安裝 Playwright、瀏覽器無法啟動），
    這種錯誤重試也不會好，呼叫端可據此停用該抓取器。
    """

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


class LLMError(Exception):
    """LLM 呼叫失敗（連不上、模型不存在、回應異常等），訊息會直接顯示給使用者。"""


class LLMCancelled(Exception):
    """使用者取消了 LLM 處理。"""


class ExportError(Exception):
    """匯出檔案失敗（沒有寫入權限、磁碟已滿等），訊息會直接顯示給使用者。"""


class PluginNotFoundError(KeyError):
    """在註冊表中找不到指定名稱的插件。"""

    def __str__(self) -> str:  # KeyError 預設會加引號，這裡改成直接顯示訊息
        return str(self.args[0]) if self.args else ""
