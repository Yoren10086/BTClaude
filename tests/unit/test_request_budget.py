from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from kama_claude.core.config import KamaConfig
from kama_claude.core.events.bus import EventBus
from kama_claude.core.llm.base import RequestLimits
from kama_claude.core.llm.types import LlmResponse, ToolCallBlock
from kama_claude.core.runner import AgentRunner
from kama_claude.core.session.manager import SessionManager
from kama_claude.core.session.store import SessionStore


class Provider:
    def __init__(self, budget: int, *responses: LlmResponse) -> None:
        self.budget = budget
        self.chat = AsyncMock(side_effect=responses)

    def request_limits(self) -> RequestLimits:
        return RequestLimits(self.budget, max_output_tokens=0, reserve_tokens=0)


async def test_request_compaction_preserves_full_transcript(tmp_path: Path) -> None:
    source = tmp_path / "large.txt"
    original = "data" * 3_000 + "original tail"
    source.write_text(original, encoding="utf-8")
    thinking = {"type": "thinking", "thinking": "reasoning", "signature": "keep verbatim"}
    provider = Provider(
        4_000,
        LlmResponse(
            stop_reason="tool_use",
            tool_calls=[
                ToolCallBlock("read", "read_file", {"path": str(source)}),
                ToolCallBlock("list", "list_dir", {"path": str(tmp_path)}),
            ],
            thinking_blocks=[thinking],
        ),
        LlmResponse(stop_reason="end_turn", text="complete"),
    )
    store = SessionStore(tmp_path / "sessions")
    config = KamaConfig()
    config.compaction.tool_result_keep = 200
    config.compaction.tool_result_limit = 400
    bus = EventBus()
    runner = AgentRunner(config, bus=bus, provider=provider, runs_dir=tmp_path)
    manager = SessionManager(store, lambda: runner, bus)
    session = await manager.create("chat")
    store.append_message(session.id, "user", "earlier task " * 2_000)
    store.append_message(session.id, "assistant", "earlier answer")
    await manager.send_message(session.id, "current request", run_id="budget-test")

    thread = store.read_messages(session.id)
    request = provider.chat.call_args.kwargs["messages"]
    assert request[0]["content"][0]["text"] == "current request"
    assert "earlier task" in request[0]["content"][1]["text"]
    assert request[1]["content"][0] == thinking
    assert {block["tool_use_id"] for block in request[2]["content"]} == {"read", "list"}
    assert "chars omitted" in request[2]["content"][0]["content"]
    assert thread[-3]["content"][0] == thinking
    assert "original tail" in thread[-2]["content"][0]["content"]
    assert thread[-1]["content"][0]["text"] == "complete"
    events = (store.runs_dir(session.id) / "budget-test" / "events.jsonl").read_text(
        encoding="utf-8"
    )
    assert "original tail" in events
    assert "context.compacted" in events


@pytest.mark.parametrize(("goal", "budget"), [("x" * 20_000, 2_000), ("small", 200)])
async def test_first_request_hard_limit_without_auto_compaction(
    tmp_path: Path, goal: str, budget: int
) -> None:
    provider = Provider(budget)
    config = KamaConfig()
    config.compaction.auto_threshold = 0
    runner = AgentRunner(config, provider=provider, runs_dir=tmp_path)
    outcome = await runner.run_and_capture(goal)
    assert outcome.reason == "context_budget_exceeded"
    provider.chat.assert_not_awaited()


async def test_cancelled_tool_batch_keeps_previous_complete_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = Provider(
        100_000,
        LlmResponse(stop_reason="tool_use", tool_calls=[ToolCallBlock("ok", "list_dir", {})]),
        LlmResponse(
            stop_reason="tool_use",
            tool_calls=[ToolCallBlock("partial", "list_dir", {}), ToolCallBlock("cancel", "list_dir", {})],
        ),
    )
    from kama_claude.core.tools.base import ToolResult

    invoke = AsyncMock(side_effect=[ToolResult(content="one"), ToolResult(content="two"), asyncio.CancelledError()])
    monkeypatch.setattr("kama_claude.core.loop.invoke_tool", invoke)
    store = SessionStore(tmp_path / "sessions")
    bus = EventBus()
    runner = AgentRunner(KamaConfig(), bus=bus, provider=provider, runs_dir=tmp_path)
    manager = SessionManager(store, lambda: runner, bus)
    session = await manager.create("chat")
    with pytest.raises(asyncio.CancelledError):
        await manager.send_message(session.id, "request")

    thread = store.read_messages(session.id)
    assert len(thread) == 3
    assert thread[-1]["content"][0]["content"] == "one"
    assert "partial" not in (store.session_dir(session.id) / "thread.jsonl").read_text(
        encoding="utf-8"
    )
