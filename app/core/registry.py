"""通用註冊表：以名稱登記與建立插件。

用法（寫插件的人）：
    from app.core.registry import fetchers

    @fetchers.register("my_fetcher")
    class MyFetcher: ...

用法（使用插件的人）：
    fetcher = fetchers.create("my_fetcher")
"""

from __future__ import annotations

from typing import Any, Callable, Generic, TypeVar

from .errors import PluginNotFoundError
from .interfaces import Exporter, Extractor, Fetcher, LLMProvider

T = TypeVar("T")


class Registry(Generic[T]):
    """名稱 -> 實作（類別或工廠函式）的對照表。

    T 是這個註冊表管理的介面型別（例如 Fetcher），讓型別檢查器知道 create() 回傳什麼。
    """

    def __init__(self, kind: str):
        self.kind = kind  # 種類名稱，用於錯誤訊息，例如「抓取器」
        # 登記的是「工廠」（通常就是類別本身），呼叫它才會產生新實例
        self._factories: dict[str, Callable[..., T]] = {}

    def register(self, name: str) -> Callable[[Callable[..., T]], Callable[..., T]]:
        """裝飾器：把類別登記為 name。名稱重複會報錯，避免插件互相蓋掉。"""

        def decorator(factory: Callable[..., T]) -> Callable[..., T]:
            if name in self._factories:
                raise ValueError(f"{self.kind}「{name}」已經登記過")
            self._factories[name] = factory
            return factory

        return decorator

    def create(self, name: str, **kwargs: Any) -> T:
        """依名稱建立實例；找不到時列出可用名稱。"""
        try:
            factory = self._factories[name]
        except KeyError:
            available = "、".join(self.names()) or "（無）"
            raise PluginNotFoundError(
                f"找不到{self.kind}「{name}」，可用的有：{available}"
            ) from None  # 隱藏 KeyError 的內部細節，只顯示整理過的訊息
        return factory(**kwargs)  # kwargs 讓插件可接收建構參數（例如 Ollama 的位址）

    def names(self) -> list[str]:
        """目前已登記的所有名稱。"""
        return sorted(self._factories)

    def __contains__(self, name: str) -> bool:
        return name in self._factories


# 四個擴充點各一個註冊表
fetchers: Registry[Fetcher] = Registry("抓取器")
extractors: Registry[Extractor] = Registry("擷取器")
providers: Registry[LLMProvider] = Registry("LLM 供應商")
exporters: Registry[Exporter] = Registry("匯出器")
