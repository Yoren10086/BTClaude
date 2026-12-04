from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from textual.widgets import Static

from kama_claude.core import app as core
from kama_claude.core.bus.envelope import HandlerError
from kama_claude.core.config import KamaConfig
from kama_claude.core.llm.base import RequestLimits
from kama_claude.core.llm.types import LlmResponse
from kama_claude.core.memory.store import ProjectMemoryStore
from kama_claude.core.runner import AgentRunner
from kama_claude.core.session.store import SessionStore
from kama_claude.core.transport.socket_client import IpcError
from kama_claude.tui.app import ChatTextArea, KamaTuiApp


async def test_daemon_tui_skills_budget_and_memory_without_model_api(
    tmp_path: Path, free_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    class LocalProvider:
        chat = AsyncMock(return_value=LlmResponse(stop_reason="end_turn", text="done"))

        def request_limits(self) -> RequestLimits:
            return RequestLimits(2_000, max_output_tokens=0, reserve_tokens=0)

    provider = LocalProvider()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    skill_dir = tmp_path / ".kama" / "skills"
    skill_dir.mkdir(parents=True)
    (skill_dir / "project-check.md").write_text("Check task: $ARGUMENTS", encoding="utf-8")
    config = KamaConfig(port=free_port)
    config.trace.enabled = False
    sessions = SessionStore(tmp_path / "sessions")
    memory = ProjectMemoryStore(tmp_path, tmp_path / "memory.sqlite3")
    monkeypatch.setattr(core, "get_config", lambda: config)
    monkeypatch.setattr(core, "setup_logging", lambda _: None)
    monkeypatch.setattr(core, "SessionStore", lambda _: sessions)
    monkeypatch.setattr(core, "ProjectMemoryStore", lambda _: memory)
    monkeypatch.setattr(core, "AgentRunner", lambda *args, **kwargs: AgentRunner(
        *args, provider=provider, **kwargs,
    ))

    daemon = asyncio.create_task(core.CoreApp().run())
    tui = KamaTuiApp("127.0.0.1", free_port)
    try:
        async with asyncio.timeout(15), tui.run_test() as pilot:
            prompt = tui.query_one("#prompt", ChatTextArea)
            while prompt.disabled:
                if daemon.done():
                    await daemon
                    pytest.fail("Core stopped before TUI connected")
                await pilot.pause(0.02)
            assert ("project-check", "") in tui._slash_items
            assert tui._client is not None
            with pytest.raises(IpcError) as invalid:
                await tui._client.send_command("memory.list", {"project": "different-workspace"})
            assert invalid.value.code == -32602

            async def submit(text: str, expected: str) -> None:
                prompt.text = text
                await pilot.press("enter")
                while not any(
                    expected in str(widget.content) for widget in tui.query("#log-view Static").results(Static)
                ):
                    await pilot.pause(0.02)

            await submit("/memory remember SQLite uses WAL", "Saved project memory #1")
            await submit("/memory list", "SQLite uses WAL")
            await submit("/memory search nonsense", "No project memories found")
            await submit("/memory forget 1", "Deleted project memory #1")
            LocalProvider.chat.assert_not_awaited()

            await submit("/project-check verify", "project-check")
            while tui._busy:
                await pilot.pause(0.02)
            assert "Check task: verify" in LocalProvider.chat.call_args.kwargs["system"]

            await submit("x" * 8_000, "Context budget exceeded")
            assert LocalProvider.chat.await_count == 1
    finally:
        daemon.cancel()
        with suppress(asyncio.CancelledError):
            await daemon


async def test_memory_rpc_errors_distinguish_disabled_and_unavailable(tmp_path: Path) -> None:
    daemon = core.CoreApp()
    with pytest.raises(HandlerError) as disabled:
        await daemon._memory_list_handler({})
    assert disabled.value.code == -32030

    daemon._memory_store = ProjectMemoryStore(tmp_path, tmp_path)
    with pytest.raises(HandlerError) as unavailable:
        await daemon._memory_list_handler({})
    assert unavailable.value.code == -32031
