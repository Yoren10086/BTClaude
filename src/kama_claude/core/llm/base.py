from __future__ import annotations

from dataclasses import dataclass
from inspect import iscoroutinefunction
from typing import Protocol

from kama_claude.core.events.bus import EventBus
from kama_claude.core.llm.types import LlmResponse

_MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "claude-sonnet-4-6": 200_000,
    "claude-haiku-4-5-20251001": 200_000,
    "claude-opus-4-7": 200_000,
}
CONTEXT_BUDGET_EXCEEDED = "context_budget_exceeded"
DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful AI assistant. "
    "Use the available tools to complete the user's goal. "
    "When the goal is fully achieved, respond with a final answer and do not call any more tools."
)


@dataclass(frozen=True)
class RequestLimits:
    context_window: int = 200_000
    max_output_tokens: int = 8192
    reserve_tokens: int = 1024

    @property
    def input_limit(self) -> int:
        return self.context_window - self.max_output_tokens - self.reserve_tokens


class ContextBudgetExceeded(ValueError):
    pass


def model_request_limits(model: str, context_window: int | None = None) -> RequestLimits:
    window = _MODEL_CONTEXT_WINDOWS.get(model, 200_000)
    if context_window is not None:
        window = context_window
    limits = RequestLimits(context_window=window)
    if limits.input_limit <= 0:
        raise ValueError("llm.context_window must exceed the output limit and reserved tokens")
    return limits


def provider_request_limits(provider: LLMProvider) -> RequestLimits:
    # Keep chat-only providers usable for callers that do not specify a model window.
    get_limits = getattr(provider, "request_limits", None)
    limits = get_limits() if callable(get_limits) and not iscoroutinefunction(get_limits) else None
    return limits if isinstance(limits, RequestLimits) else RequestLimits()


class LLMProvider(Protocol):
    def request_limits(self) -> RequestLimits: ...

    # 流式调用 LLM 并发布进度事件，返回完整响应
    async def chat(
        self,
        messages: list[dict[str, object]],
        tool_schemas: list[dict[str, object]],
        bus: EventBus,
        run_id: str,
        *,
        step: int = 0,
        system: str | None = None,
    ) -> LlmResponse: ...
