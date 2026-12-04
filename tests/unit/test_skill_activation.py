from __future__ import annotations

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
from kama_claude.core.skills.loader import SkillLoader, SkillLoadError


class Provider:
    def __init__(self, *responses: LlmResponse) -> None:
        self.chat = AsyncMock(side_effect=responses)

    def request_limits(self) -> RequestLimits:
        return RequestLimits()


def project_skills(tmp_path: Path) -> Path:
    skills = tmp_path / ".kama" / "skills"
    skills.mkdir(parents=True)
    (skills / "review.md").write_text(
        "---\nname: review\ndescription: Inspect source code.\ntags: [审查, source]\n"
        "allowed_tools:\n  - read_file\n---\nReview marker $ARGUMENTS",
        encoding="utf-8",
    )
    return skills


async def test_explicit_skill_renders_system_prompt_and_preserves_slash(tmp_path: Path) -> None:
    project_skills(tmp_path)
    provider = Provider(*(LlmResponse(stop_reason="end_turn", text="done") for _ in range(2)))
    bus = EventBus()
    runner = AgentRunner(KamaConfig(), bus=bus, provider=provider, skill_loader=SkillLoader(tmp_path))
    store = SessionStore(tmp_path / "sessions")
    manager = SessionManager(store, lambda: runner, bus)
    session = await manager.create("chat")
    await manager.send_message(session.id, "/review src/")
    await manager.send_message(session.id, "/review")

    first, second = [call.kwargs for call in provider.chat.await_args_list]
    assert "Review marker src/" in first["system"]
    assert "$ARGUMENTS" not in second["system"]
    assert first["messages"][0]["content"] == "/review src/"
    assert {tool["name"] for tool in first["tool_schemas"]} == {"read_file"}
    assert store.read_messages(session.id)[0]["content"] == "/review src/"


async def test_skill_activation_filters_schemas_and_execution_per_run(tmp_path: Path) -> None:
    project_skills(tmp_path)
    output = tmp_path / "should-not-exist"
    load = ToolCallBlock("load", "load_skill", {"name": "review"})
    write = ToolCallBlock("write", "write_file", {"path": str(output), "content": "side effect"})
    provider = Provider(
        LlmResponse(stop_reason="tool_use", tool_calls=[load, write]),
        LlmResponse(stop_reason="tool_use", tool_calls=[load]),
        LlmResponse(stop_reason="tool_use", tool_calls=[write]),
        LlmResponse(stop_reason="end_turn", text="done"),
        LlmResponse(stop_reason="end_turn", text="independent"),
    )
    runner = AgentRunner(
        KamaConfig(), provider=provider, runs_dir=tmp_path, skill_loader=SkillLoader(tmp_path)
    )
    assert (await runner.run_and_capture("审查 source code")).status == "success"
    assert (await runner.run_and_capture("unrelated question")).status == "success"

    initial, retry, active, denied, independent = [
        call.kwargs for call in provider.chat.await_args_list
    ]
    assert "Inspect source code." in str(initial["messages"])
    assert "Review marker" not in str(initial["messages"]) + initial["system"]
    assert all(block["is_error"] for block in retry["messages"][-1]["content"])
    assert "Review marker 审查 source code" in active["system"]
    assert "Review marker" not in str(active["messages"])
    assert {tool["name"] for tool in active["tool_schemas"]} == {"read_file"}
    assert denied["messages"][-1]["content"][0]["is_error"]
    assert "Review marker" not in independent["system"]
    assert "load_skill" in {tool["name"] for tool in independent["tool_schemas"]}
    assert not output.exists()


def test_catalog_reads_only_metadata_and_load_rejects_invalid_paths(tmp_path: Path) -> None:
    skills = project_skills(tmp_path)
    (skills / "bad.md").write_bytes(b"---\ndescription: inspect\n---\n\xff")
    (skills / "large.md").write_text("a" * 8_001, encoding="utf-8")
    loader = SkillLoader(tmp_path)
    assert loader.match("请审查代码")[0].name == "review"
    assert "bad" in loader.list_all()
    for name in ("bad", "large", "../review", "C:/review"):
        with pytest.raises(SkillLoadError):
            loader.load(name)
