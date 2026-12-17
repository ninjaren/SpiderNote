"""整理服務：把長文切段，逐段交給 LLM 整理，必要時再合併成一份。

本服務只依賴 LLMProvider 介面，不知道背後是 Ollama 還是別家，也不碰任何視窗元件。
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import Callable

from app.core.errors import LLMCancelled
from app.core.interfaces import LLMProvider

MERGE_INSTRUCTION = (
    "以下是同一份長文被分段整理後的各段結果。請合併成一份完整、通順、不重複的最終版本，"
    "保留重要資訊與原本的整理格式。\n原本的整理指令是：\n{instruction}"
)


@dataclass(frozen=True)
class Preset:
    """內建的整理指令範本。merge=True 表示分段後要再合併成一份（適合摘要類）。"""

    name: str
    instruction: str
    merge: bool


PRESETS: list[Preset] = [
    Preset("摘要", "請用繁體中文將內容摘要成一份精簡的摘要，保留最重要的資訊。", True),
    Preset("重點條列", "請用繁體中文整理成條列式重點，依主題分組，每點簡短清楚，使用 Markdown 清單格式。", True),
    Preset("整理成文章", "請將內容整理成結構清楚、段落分明、語句通順的文章，去除重複與無關的雜訊（如選單、廣告、版權宣告）。"
                         "使用 Markdown 標題分段。", False),
    Preset("翻譯成繁體中文", "請將內容完整翻譯成繁體中文，保留原本的段落結構，不要省略內容。", False),
]


def split_text(text: str, max_chars: int) -> list[str]:
    """把長文切成每段不超過 max_chars 的片段，盡量在段落邊界切開。"""
    text = text.strip()
    if not text:
        return []

    # 先拆成不超過 max_chars 的「單位」：以空行分段，過長的段落再依行、句子、硬切
    units: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        units.extend(_split_long(para.strip(), max_chars))

    # 再把相鄰的單位湊在一起，每塊盡量接近（但不超過）max_chars，減少呼叫 LLM 的次數
    chunks: list[str] = []
    current = ""
    for unit in units:
        if not unit:
            continue
        # +2 是兩個單位之間要補的「\n\n」
        if current and len(current) + len(unit) + 2 > max_chars:
            chunks.append(current)  # 放不下了：目前這塊定案，從新單位開始下一塊
            current = unit
        else:
            current = f"{current}\n\n{unit}" if current else unit
    if current:
        chunks.append(current)
    return chunks


def _split_long(para: str, max_chars: int) -> list[str]:
    """把單一過長段落切小：先依換行，再依句號，最後硬切。"""
    if len(para) <= max_chars:
        return [para]
    pieces: list[str] = []
    # 依換行或句末標點切成小句，但保留標點（(?<=...) 是「往回看」，在標點後面切、不吃掉標點）
    for sentence in re.split(r"(?<=[\n。！？!?；;.])", para):
        while len(sentence) > max_chars:  # 單句仍過長（例如沒有標點的長字串）就硬切
            pieces.append(sentence[:max_chars])
            sentence = sentence[max_chars:]
        if sentence:
            pieces.append(sentence)
    # 把小句重新湊成接近 max_chars 的區塊
    merged: list[str] = []
    buf = ""
    for p in pieces:
        if buf and len(buf) + len(p) > max_chars:
            merged.append(buf.strip())
            buf = p
        else:
            buf += p
    if buf.strip():
        merged.append(buf.strip())
    return merged


class Polisher:
    """整理流程。

    on_progress：進度文字（例如「整理第 2／5 段…」）
    on_text：LLM 串流輸出的文字片段，供介面即時顯示
    on_reset：要清空已顯示的內容時呼叫（進入「合併」階段前）
    """

    def __init__(
        self,
        provider: LLMProvider,
        chunk_chars: int = 3500,
        on_progress: Callable[[str], None] | None = None,
        on_text: Callable[[str], None] | None = None,
        on_reset: Callable[[], None] | None = None,
    ):
        self.provider = provider
        self.chunk_chars = chunk_chars  # 每段最大字數；要配合模型的上下文長度
        # 三個回呼都有預設的「什麼都不做」版本，呼叫時就不必每次檢查是否為 None
        self._on_progress = on_progress or (lambda msg: None)
        self._on_text = on_text or (lambda s: None)
        self._on_reset = on_reset or (lambda: None)

    def polish(
        self,
        text: str,
        instruction: str,
        merge: bool = False,
        cancel: threading.Event | None = None,
    ) -> str:
        """整理 text 並回傳結果。失敗丟出 LLMError，取消丟出 LLMCancelled。"""
        chunks = split_text(text, self.chunk_chars)
        if not chunks:
            return ""

        # 第一階段：逐段整理（map）
        total = len(chunks)
        results: list[str] = []
        for i, chunk in enumerate(chunks, 1):
            self._check_cancel(cancel)
            self._on_progress(f"整理第 {i}／{total} 段…" if total > 1 else "整理中…")
            if results:
                self._on_text("\n\n")  # 各段結果之間空一行
            results.append(self.provider.generate(instruction, chunk, self._on_text, cancel))

        combined = "\n\n".join(r for r in results if r)  # 過濾掉 LLM 回傳空字串的段落
        if total == 1 or not merge:  # 只有一段，或指令性質不需要合併（翻譯、改寫等）
            return combined

        # 合併階段：各段結果太長就不合併（會超過模型上下文），維持分段結果並提示
        if len(combined) > self.chunk_chars * 2:
            self._on_progress("分段結果太長，已略過合併，直接串接各段")
            return combined

        # 第二階段：把各段結果再交給 LLM 合併成一份（reduce）
        self._check_cancel(cancel)
        self._on_progress("合併各段結果…")
        self._on_reset()  # 清掉畫面上的分段結果，改顯示合併後的串流輸出
        merged = self.provider.generate(
            MERGE_INSTRUCTION.format(instruction=instruction), combined, self._on_text, cancel
        )
        return merged or combined  # 合併結果若是空的，退回分段結果，不讓使用者白等

    @staticmethod
    def _check_cancel(cancel: threading.Event | None) -> None:
        """在每個階段之間檢查是否被使用者取消。"""
        if cancel is not None and cancel.is_set():
            raise LLMCancelled()
