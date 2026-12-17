"""依設定建立 LLM 供應商（介面層透過這裡取得供應商，不直接認識具體插件）。"""

from __future__ import annotations

from app.core.interfaces import LLMProvider
from app.core.registry import providers
from app.core.settings import Settings
from app.plugins import load_builtin_plugins


def create_provider(settings: Settings, model: str | None = None, url: str | None = None) -> LLMProvider:
    """建立設定中指定的供應商。model、url 可臨時覆蓋設定值（例如使用者剛在畫面上改過）。"""
    load_builtin_plugins()
    if settings.llm_provider == "ollama":
        return providers.create(
            "ollama",
            base_url=url if url is not None else settings.ollama_url,
            model=model if model is not None else settings.ollama_model,
        )
    # 其他供應商加入後，在這裡補上各自需要的參數
    return providers.create(settings.llm_provider)
