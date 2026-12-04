from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from kama_claude.core.config import KamaConfig
from kama_claude.core.events.bus import EventBus
from kama_claude.core.llm.base import RequestLimits
from kama_claude.core.llm.types import LlmResponse, ToolCallBlock
from kama_claude.core.memory.store import MemoryQuotaExceeded, MemoryUnavailable, ProjectMemoryStore
from kama_claude.core.memory.tool import SearchMemoryTool
from kama_claude.core.runner import AgentRunner
from kama_claude.core.session.manager import SessionManager
from kama_claude.core.session.store import SessionStore
from kama_claude.core.skills.loader import SkillLoader
from kama_claude.core.subagent.registry import BackgroundTaskRegistry
from kama_claude.core.subagent.tool import SpawnAgentTool


async def test_project_scope_persistence_and_concurrent_deduplication(tmp_path: Path) -> None:
    db = tmp_path / "memory.sqlite3"
    project = tmp_path / "project"
    project.mkdir()
    store = ProjectMemoryStore(project, db)
    alias = ProjectMemoryStore(project / ".." / "project", db)
    entries = await asyncio.gather(
        store.remember("  Ｐｙｔｈｏｎ   3.12  "),
        alias.remember("Python 3.12", "constraint"),
    )
    assert entries[0].id == entries[1].id
    assert entries[0].created_at == entries[1].created_at
    restarted = ProjectMemoryStore(project, db)
    assert (await restarted.search("python"))[0].id == entries[0].id
    assert await restarted.search("garbage") == []

    unrelated = ProjectMemoryStore(tmp_path / "checkout", db)
    assert await unrelated.list() == []
    assert not await unrelated.forget(entries[0].id)
    assert await restarted.forget(entries[0].id)
    assert await store.search("python") == []


async def test_quota_preserves_existing_updates_under_concurrent_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("kama_claude.core.memory.store._PROJECT_QUOTA", 2)
    store = ProjectMemoryStore(tmp_path, tmp_path / "db")
    entry = await store.remember("existing")
    writes = await asyncio.gather(
        store.remember("separate one"),
        store.remember("separate two"),
        return_exceptions=True,
    )
    assert sum(isinstance(result, MemoryQuotaExceeded) for result in writes) == 1
    updated = await store.remember("EXISTING", "preference")
    assert updated.id == entry.id
    assert updated.kind == "preference"


class Provider:
    def __init__(self) -> None:
        self.chat = AsyncMock(return_value=LlmResponse(stop_reason="end_turn", text="done"))

    def request_limits(self) -> RequestLimits:
        return RequestLimits()


async def test_recall_only_enriches_related_requests_and_is_absent_when_disabled(
    tmp_path: Path,
) -> None:
    project = ProjectMemoryStore(tmp_path, tmp_path / "memory.sqlite3")
    saved = await project.remember("测试库用 SQLite <historical> with WAL.")
    bus = EventBus()
    provider = Provider()
    store = SessionStore(tmp_path / "sessions")
    config = KamaConfig()
    runner = AgentRunner(config, bus=bus, provider=provider, memory_store=project)
    manager = SessionManager(store, lambda: runner, bus)
    session = await manager.create("chat")
    await manager.send_message(session.id, "测试库用什么？")
    request = provider.chat.call_args.kwargs
    data = next(
        block["text"] for block in request["messages"][0]["content"][1:]
        if block["text"].startswith("Project memory")
    )
    assert "<historical>" not in data
    assert json.loads(data.splitlines()[1])["text"] == saved.text
    assert str(saved.id) in data
    assert "historical data" in request["system"]
    assert store.read_messages(session.id)[0]["content"] == "测试库用什么？"
    assert saved.text not in str(store.read_messages(session.id))
    assert "search_memory" in {tool["name"] for tool in request["tool_schemas"]}

    await manager.send_message((await manager.create("chat")).id, "unrelated question")
    assert "Project memory" not in str(provider.chat.call_args.kwargs["messages"])
    result = await SearchMemoryTool(project).invoke({"query": "SQLite"})
    assert not result.is_error
    assert "historical data" in result.content
    assert "<historical>" not in result.content

    config.memory.enabled = False
    disabled = AgentRunner(config, provider=provider, runs_dir=tmp_path, memory_store=project)
    await disabled.run_and_capture("SQLite")
    request = provider.chat.call_args.kwargs
    assert "Project memory" not in str(request["messages"])
    assert "search_memory" not in {tool["name"] for tool in request["tool_schemas"]}


async def test_storage_failure_skips_recall_but_reports_explicit_error(tmp_path: Path) -> None:
    broken = ProjectMemoryStore(tmp_path, tmp_path)
    with pytest.raises(MemoryUnavailable):
        await broken.list()
    provider = Provider()
    runner = AgentRunner(KamaConfig(), provider=provider, runs_dir=tmp_path, memory_store=broken)
    assert (await runner.run_and_capture("database")).status == "success"
    assert "Project memory" not in str(provider.chat.call_args.kwargs["messages"])
    assert (await SearchMemoryTool(broken).invoke({"query": "database"})).is_error


async def test_parallel_subagents_use_their_own_skill_state_and_memory_query(
    tmp_path: Path,
) -> None:
    project = ProjectMemoryStore(tmp_path, tmp_path / "memory.sqlite3")
    path = tmp_path / ".kama" / "skills"
    path.mkdir(parents=True)
    for name in ("alpha", "beta"):
        (path / f"{name}.md").write_text(f"Skill body for {name}.", encoding="utf-8")
        await project.remember(f"{name} uses a separate database.")

    provider = Provider()
    delegated: dict[str, str] = {}

    def model_response(**request: object) -> LlmResponse:
        run_id = str(request["run_id"])
        if request["step"] == 1:
            messages = str(request["messages"])
            name = "alpha" if "alpha uses" in messages else "beta"
            delegated[run_id] = name
            assert f"{name} uses a separate database." in messages
            other = "beta" if name == "alpha" else "alpha"
            assert f"{other} uses a separate database." not in messages
            assert "Skill body" not in str(request["system"])
            return LlmResponse(
                stop_reason="tool_use",
                tool_calls=[ToolCallBlock(run_id, "load_skill", {"name": name})],
            )
        name = delegated[run_id]
        assert f"Skill body for {name}." in str(request["system"])
        return LlmResponse(stop_reason="end_turn", text=name)

    provider.chat.side_effect = model_response
    tasks = BackgroundTaskRegistry()
    spawn = SpawnAgentTool(
        provider=provider, parent_bus=EventBus(), parent_run_id="parent",
        permission_manager=None, max_steps=3, task_registry=tasks, runs_dir=tmp_path / "runs",
        session_id="", skill_loader=SkillLoader(tmp_path), memory_store=project,
    )
    started = await asyncio.gather(*(spawn.invoke({
        "description": name, "prompt": name, "run_in_background": True,
    }) for name in ("alpha", "beta")))
    results = []
    for result in started:
        run_id = result.content.split("run_id=", 1)[1].split(".", 1)[0]
        child = tasks.get(run_id)
        assert child is not None
        results.append(child)
    await asyncio.gather(*(task for task, _ in results))
    assert [context.result for _, context in results] == ["alpha", "beta"]
