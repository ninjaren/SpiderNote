"""LLM 相關的背景執行緒：整理文字、讀取模型清單。

和爬取執行緒一樣，LLM 呼叫可能很久（本機跑大模型），絕不能在主執行緒做。
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from app.core.errors import LLMCancelled, LLMError
from app.services.polish import Polisher


class PolishThread(QThread):
    """在背景執行一次 LLM 整理；結果、失敗、取消各用一個訊號通知畫面。"""

    progress = Signal(str)  # 進度文字
    text = Signal(str)  # 串流輸出的文字片段
    reset = Signal()  # 要求清空已顯示內容（進入合併階段）
    polish_done = Signal(str)  # 最終結果
    polish_failed = Signal(str)  # 失敗訊息
    polish_cancelled = Signal()

    def __init__(self, provider, source: str, instruction: str, merge: bool, chunk_chars: int, parent=None):
        super().__init__(parent)
        self._cancel = threading.Event()  # 執行緒安全的旗標：主執行緒設定、背景執行緒檢查
        self._source = source
        self._instruction = instruction
        self._merge = merge
        self._polisher = Polisher(
            provider,
            chunk_chars=chunk_chars,
            on_progress=self.progress.emit,
            on_text=self.text.emit,
            on_reset=self.reset.emit,
        )

    def cancel(self) -> None:
        """要求取消（可從主執行緒呼叫）。"""
        self._cancel.set()

    def run(self) -> None:
        # 例外分三層處理：使用者取消 → 已知的 LLM 錯誤（訊息可直接給人看）→ 其他未預期錯誤
        try:
            result = self._polisher.polish(self._source, self._instruction, self._merge, self._cancel)
        except LLMCancelled:
            self.polish_cancelled.emit()
        except LLMError as e:
            self.polish_failed.emit(str(e))
        except Exception as e:  # 未預期的錯誤也要回報到畫面，不能讓執行緒默默消失
            self.polish_failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.polish_done.emit(result)


class ModelsThread(QThread):
    """讀取供應商的模型清單（同時確認連線）。"""

    models_loaded = Signal(list)
    models_failed = Signal(str)

    def __init__(self, provider, parent=None):
        super().__init__(parent)
        self._provider = provider

    def run(self) -> None:
        try:
            self.models_loaded.emit(self._provider.list_models())
        except LLMError as e:
            self.models_failed.emit(str(e))
        except Exception as e:
            self.models_failed.emit(f"{type(e).__name__}: {e}")
