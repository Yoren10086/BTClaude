from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from kama_claude.core.bus.events import (
    ContextCompactedEvent,
    StepFinishedEvent,
    StepStartedEvent,
    ToolCallFailedEvent,
)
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
from kama_claude.core.memory.recall import recall_for_run
from kama_claude.core.skills.tool import LoadSkillTool
from kama_claude.core.tools.invocation import invoke_tool
from kama_claude.core.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from kama_claude.core.memory.store import ProjectMemoryStore
    from kama_claude.core.permissions.manager import PermissionManager
    from kama_claude.core.skills.loader import SkillLoader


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
        skill_loader: SkillLoader | None = None,
        memory_store: ProjectMemoryStore | None = None,
    ) -> None:
        self._provider = provider
        self._registry = registry
        self._bus = bus
        self._permission_manager = permission_manager
        self._compaction = compaction or CompactionConfig()
        self._session_id = session_id
        self._skill_loader = skill_loader
        self._memory_store = memory_store

    # 驱动 plan→act→observe 循环直到上下文终止；CancelledError 向上传播
    async def run(self, context: ExecutionContext) -> None:
        limits = provider_request_limits(self._provider)
        summarized_groups = 0
        if self._memory_store is not None:
            context.project_memory_enabled = True
            if context.active_skill is None:
                context.recalled_memories = await recall_for_run(
                    self._memory_store, context.goal, context.run_id
                )
        base_registry = self._registry.restricted(exclude={"load_skill"})
        if context.active_skill is not None:
            await context.active_skill.announce(self._bus, context.run_id)
        elif self._skill_loader is not None:
            context.skill_candidates = [
                json.dumps({"name": skill.name, "description": skill.description[:200]},
                           ensure_ascii=False)
                for skill in self._skill_loader.match(context.goal)
            ]
            base_registry.register(LoadSkillTool(self._skill_loader, context, self._bus))

        while not context.is_done():
            active = context.active_skill
            registry = base_registry if active is None else base_registry.restricted(
                active.skill.allowed_tools or None, exclude={"load_skill"}
            )
            context.step += 1
            await self._bus.publish(
                StepStartedEvent(run_id=context.run_id, step=context.step, ts=_now())
            )

            # [plan] call LLM — API errors terminate the run
            try:
                request = prepare_request(context, registry, limits, self._compaction)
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
                results = await self._execute_tools(context, response, registry)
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
        self, context: ExecutionContext, response: LlmResponse, registry: ToolRegistry
    ) -> list[dict[str, object]]:
        if len(response.tool_calls) > 1 and any(
            call.name == "load_skill" for call in response.tool_calls
        ):
            message = (
                "Error: load_skill must be the only tool call in its batch. Retry it on its own."
            )
            for call in response.tool_calls:
                await self._bus.publish(ToolCallFailedEvent(
                    run_id=context.run_id, tool_use_id=call.id, tool_name=call.name,
                    error_class="schema_error", error_message=message, elapsed_ms=0, ts=_now(),
                ))
            return [tool_result_block(call.id, message, True) for call in response.tool_calls]
        results = []
        for call in response.tool_calls:
            if response.stop_reason == "tool_use":
                result = await invoke_tool(
                    registry, call, self._bus, context.run_id,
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
