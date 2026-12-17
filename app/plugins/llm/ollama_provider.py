"""Ollama 供應商：呼叫本機 Ollama 服務（預設 http://localhost:11434）整理文字。

Ollama 在本機執行，資料不會離開你的電腦。
"""

from __future__ import annotations

import json
import threading
from typing import Callable

import requests

from app.core.errors import LLMCancelled, LLMError
from app.core.prompts import build_messages
from app.core.registry import providers

DEFAULT_URL = "http://localhost:11434"


class _ThinkFilter:
    """過濾串流中的 <think>…</think> 區塊。

    部分推理模型（例如 qwen3）會把思考過程放在 <think> 標籤內輸出，
    這些不是整理結果，要拿掉。標籤可能被切在兩個串流片段中間，所以要保留殘段。
    """

    OPEN = "<think>"
    CLOSE = "</think>"

    def __init__(self) -> None:
        self._buf = ""  # 尚未輸出的文字：可能含不完整的標籤，要等下一段才能判斷
        self._in_think = False  # 目前是否位於 <think> 區塊之內

    @staticmethod
    def _partial_suffix(buf: str, tag: str) -> int:
        """buf 結尾有幾個字元可能是 tag 的開頭（尚未收完整）。"""
        for n in range(min(len(tag) - 1, len(buf)), 0, -1):
            if buf.endswith(tag[:n]):
                return n
        return 0

    def feed(self, chunk: str) -> str:
        """輸入一段串流文字，回傳可以顯示的部分。"""
        self._buf += chunk
        out: list[str] = []
        # 一段文字裡可能同時含有多個標籤，所以用迴圈反覆處理直到沒有可判斷的內容
        while True:
            if self._in_think:
                # 思考中：尋找結束標籤，找到前的內容全部丟棄
                idx = self._buf.find(self.CLOSE)
                if idx == -1:
                    # 沒找到：只保留結尾可能是「</think>」開頭的殘段，其餘丟棄
                    keep = self._partial_suffix(self._buf, self.CLOSE)
                    self._buf = self._buf[len(self._buf) - keep:] if keep else ""
                    break
                self._buf = self._buf[idx + len(self.CLOSE):]
                self._in_think = False
            else:
                # 一般輸出：尋找開始標籤，標籤之前的內容都是正式結果
                idx = self._buf.find(self.OPEN)
                if idx == -1:
                    # 沒找到：結尾若可能是「<think>」的開頭就先留著，其餘輸出
                    keep = self._partial_suffix(self._buf, self.OPEN)
                    cut = len(self._buf) - keep
                    out.append(self._buf[:cut])
                    self._buf = self._buf[cut:]
                    break
                out.append(self._buf[:idx])
                self._buf = self._buf[idx + len(self.OPEN):]
                self._in_think = True
        return "".join(out)

    def flush(self) -> str:
        """串流結束時，吐出剩下的殘段（思考中的內容直接丟棄）。"""
        rest = "" if self._in_think else self._buf
        self._buf = ""
        return rest


@providers.register("ollama")
class OllamaProvider:
    """透過 Ollama 的 HTTP API 整理文字（串流輸出、可隨時取消）。"""

    def __init__(
        self,
        base_url: str = DEFAULT_URL,
        model: str = "",
        num_ctx: int = 8192,
        timeout: float = 300.0,
    ):
        self.base_url = (base_url or DEFAULT_URL).rstrip("/")
        self.model = model
        # Ollama 預設的上下文長度很小，超過會「靜默截斷」輸入，必須明確指定
        self.num_ctx = num_ctx
        self.timeout = timeout  # 等待回應資料的最長秒數（本機跑大模型第一個字可能很慢）

    # ------------------------------------------------------------------
    def list_models(self) -> list[str]:
        """列出本機已下載的模型；也用來確認 Ollama 是否在執行。"""
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=3)
            resp.raise_for_status()
            return sorted(m["name"] for m in resp.json().get("models", []))
        except requests.ConnectionError:
            raise LLMError(f"無法連線到 Ollama（{self.base_url}），請先啟動 Ollama") from None
        except (requests.RequestException, ValueError, KeyError) as e:
            raise LLMError(f"讀取模型清單失敗：{type(e).__name__}") from e

    def generate(
        self,
        instruction: str,
        text: str,
        on_chunk: Callable[[str], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> str:
        if not self.model:
            raise LLMError("尚未選擇模型")

        # 先要求關閉「思考模式」以加快速度；不支援的模型會拒絕，再退回不帶該參數重試
        try:
            return self._chat(instruction, text, on_chunk, cancel, think=False)
        except _ThinkUnsupported:
            return self._chat(instruction, text, on_chunk, cancel, think=None)

    # ------------------------------------------------------------------
    def _chat(self, instruction, text, on_chunk, cancel, think: bool | None) -> str:
        """送出一次聊天請求並收完串流回應。think=None 表示不帶 think 參數。"""
        payload: dict = {
            "model": self.model,
            "messages": build_messages(instruction, text),
            "stream": True,
            "options": {"num_ctx": self.num_ctx},
        }
        if think is not None:
            payload["think"] = think

        try:
            resp = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                stream=True,
                timeout=(5, self.timeout),  # (連線逾時, 等待資料逾時)：連不上要快速失敗，生成則可以慢
            )
        except requests.ConnectionError:
            raise LLMError(f"無法連線到 Ollama（{self.base_url}），請先啟動 Ollama") from None
        except requests.RequestException as e:
            raise LLMError(f"連線失敗：{type(e).__name__}") from e

        finished = threading.Event()
        if cancel is not None:
            # 等待第一個字時主執行緒讀取會被卡住，所以另開監看執行緒，被取消時直接關閉連線
            threading.Thread(target=self._watch_cancel, args=(resp, cancel, finished), daemon=True).start()

        think_filter = _ThinkFilter()
        parts: list[str] = []

        def emit(piece: str) -> None:
            if piece:
                parts.append(piece)
                if on_chunk:
                    on_chunk(piece)

        try:
            with resp:
                if resp.status_code != 200:
                    self._raise_http_error(resp, think)
                # Ollama 串流格式是 NDJSON：每一行是一個 JSON 物件，最後一個帶 done=true
                for line in resp.iter_lines():
                    if cancel is not None and cancel.is_set():
                        raise LLMCancelled()
                    if not line:
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise LLMError(f"Ollama 回報錯誤：{data['error']}")
                    emit(think_filter.feed(data.get("message", {}).get("content", "")))
                    if data.get("done"):
                        break
                emit(think_filter.flush())
        except (requests.RequestException, ValueError) as e:
            # 取消時我們自己關閉連線，會在這裡冒出例外，要還原成「已取消」
            if cancel is not None and cancel.is_set():
                raise LLMCancelled() from e
            if isinstance(e, ValueError):
                raise LLMError("Ollama 回應格式無法解析") from e
            raise LLMError(f"與 Ollama 通訊中斷：{type(e).__name__}") from e
        finally:
            finished.set()

        if cancel is not None and cancel.is_set():
            raise LLMCancelled()
        return "".join(parts).strip()

    @staticmethod
    def _watch_cancel(resp: requests.Response, cancel: threading.Event, finished: threading.Event) -> None:
        """監看執行緒：每 0.2 秒檢查一次是否被取消；請求正常結束（finished）就自行退出。"""
        while not finished.wait(0.2):
            if cancel.is_set():
                resp.close()
                return

    @staticmethod
    def _raise_http_error(resp: requests.Response, think: bool | None) -> None:
        """把非 200 的回應轉成使用者看得懂的 LLMError（或要求以不帶 think 重試）。"""
        try:
            message = resp.json().get("error", "")
        except ValueError:
            message = resp.text[:200]
        if resp.status_code == 400 and think is not None and "think" in message.lower():
            raise _ThinkUnsupported()
        if resp.status_code == 404:
            raise LLMError(f"找不到模型。{message}（可用 ollama pull 模型名稱 下載）")
        raise LLMError(f"Ollama 錯誤（HTTP {resp.status_code}）：{message}")


class _ThinkUnsupported(Exception):
    """模型不支援 think 參數，需改用不帶該參數的請求重試（內部使用）。"""
