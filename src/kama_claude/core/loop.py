from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from kama_claude.core.bus.events import ContextCompactedEvent, StepFinishedEvent, StepStartedEvent
from kama_claude.core.compact.budget import prepare_request
from kama_claude.core.config import CompactionConfig
from kama_claude.core.context import ExecutionContext, tool_result_block
from kama_claude.core.events.bus import EventBus
from kama_claude.core.llm.base import (
    CONTEXT_BUDGET_EXCEEDED,
    ContextBudgetExceeded,
    LLMProvider,
    provider_request_limits,
)
from kama_claude.core.llm.types import LlmResponse
from kama_claude.core.tools.invocation import invoke_tool
from kama_claude.core.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from kama_claude.core.permissions.manager import PermissionManager


log = logging.getLogger(__name__)

def _now() -> str:
    return datetime.now(UTC).isoformat()


class AgentLoop:
    def __init__(
        self,
        provider: LLMProvider,
        registry: ToolRegistry,
        bus: EventBus,
        *,
        permission_manager: PermissionManager | None = None,
        compaction: CompactionConfig | None = None,
        session_id: str = "",
    ) -> None:
        self._provider = provider
        self._registry = registry
        self._bus = bus
        self._permission_manager = permission_manager
        self._compaction = compaction or CompactionConfig()
        self._session_id = session_id

    # 驱动 plan→act→observe 循环直到上下文终止；CancelledError 向上传播
    async def run(self, context: ExecutionContext) -> None:
        limits = provider_request_limits(self._provider)
        summarized_groups = 0
        while not context.is_done():
            context.step += 1
            await self._bus.publish(
                StepStartedEvent(run_id=context.run_id, step=context.step, ts=_now())
            )

            # [plan] call LLM — API errors terminate the run
            try:
                request = prepare_request(context, self._registry, limits, self._compaction)
                if request.summarized_groups > summarized_groups:
                    summarized_groups = request.summarized_groups
                    await self._bus.publish(ContextCompactedEvent(
                        session_id=self._session_id,
                        run_id=context.run_id,
                        original_tokens=request.original_tokens,
                        summary_tokens=request.summary_tokens,
                        ts=_now(),
                    ))
                response = await self._provider.chat(
                    messages=request.messages,
                    tool_schemas=request.tools,
                    bus=self._bus,
                    run_id=context.run_id,
                    step=context.step,
                    system=request.system,
                )
            except asyncio.CancelledError:
                context.mark_failed("cancelled")
                raise
            except ContextBudgetExceeded as exc:
                log.info("run %s exceeded context budget: %s", context.run_id, exc)
                context.mark_failed(CONTEXT_BUDGET_EXCEEDED)
                await self._bus.publish(
                    StepFinishedEvent(run_id=context.run_id, step=context.step, ts=_now())
                )
                break
            except Exception:
                logging.getLogger(__name__).exception(
                    "LLM call failed run_id=%s step=%d", context.run_id, context.step
                )
                context.mark_failed("llm_error")
                break

            # [observe] append assistant content blocks to context
            # thinking blocks must come first and be preserved verbatim for extended thinking mode
            blocks: list[dict[str, object]] = list(response.thinking_blocks)
            if response.text:
                blocks.append({"type": "text", "text": response.text})
            for tc in response.tool_calls:
                blocks.append(
                    {"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.input}
                )
            try:
                results = await self._execute_tools(context, response)
            except asyncio.CancelledError:
                context.mark_failed("cancelled")
                raise
            context.record_exchange(blocks, results)

            # Termination check — end_turn wins over max_steps if both hit on same step
            if response.stop_reason == "end_turn":
                context.result = response.text or ""
                context.mark_success()
            elif context.step >= context.max_steps:
                context.mark_failed("exceeded_max_steps")

            await self._bus.publish(
                StepFinishedEvent(run_id=context.run_id, step=context.step, ts=_now())
            )

    async def _execute_tools(
        self, context: ExecutionContext, response: LlmResponse
    ) -> list[dict[str, object]]:
        results = []
        for call in response.tool_calls:
            if response.stop_reason == "tool_use":
                result = await invoke_tool(
                    self._registry, call, self._bus, context.run_id,
                    permission_manager=self._permission_manager,
                    session_id=self._session_id,
                )
                results.append(tool_result_block(call.id, result.content, result.is_error))
            else:
                message = (
                    "Error: output token limit reached before this tool call could be completed. "
                    "Please break the task into smaller steps and try again."
                    if response.stop_reason == "max_tokens"
                    else "Error: the model ended the response before executing this tool call."
                )
                results.append(tool_result_block(call.id, message, True))
        return results
