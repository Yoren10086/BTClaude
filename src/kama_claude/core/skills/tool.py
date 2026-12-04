from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import BaseModel

from kama_claude.core.bus.events import SkillInvokedEvent
from kama_claude.core.skills.loader import Skill, SkillLoader, SkillLoadError
from kama_claude.core.tools.base import BaseTool, ToolResult

if TYPE_CHECKING:
    from kama_claude.core.context import ExecutionContext
    from kama_claude.core.events.bus import EventBus


@dataclass(frozen=True)
class SkillActivation:
    skill: Skill
    arguments: str
    prompt: str
    explicit: bool = False

    async def announce(self, bus: EventBus, run_id: str) -> None:
        await bus.publish(SkillInvokedEvent(
            skill_name=self.skill.name,
            arguments=self.arguments if self.explicit else "",
            run_id=run_id,
            ts=datetime.now(UTC).isoformat(),
        ))


class LoadSkillParams(BaseModel):
    name: str


class LoadSkillTool(BaseTool):
    name = "load_skill"
    description = "Load one Skill by name. Call this tool on its own before using other tools."
    input_schema = {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "Name of the Skill to load"}},
        "required": ["name"],
    }
    params_model = LoadSkillParams

    def __init__(self, loader: SkillLoader, context: ExecutionContext, bus: EventBus) -> None:
        self._loader = loader
        self._context = context
        self._bus = bus

    async def invoke(self, params: dict[str, object]) -> ToolResult:
        name = LoadSkillParams.model_validate(params).name
        if self._context.active_skill is not None:
            return ToolResult(content="A Skill is already active.", is_error=True)
        try:
            skill = self._loader.load(name)
        except SkillLoadError as exc:
            return ToolResult(content=str(exc), is_error=True)
        goal = self._context.goal
        active = SkillActivation(skill, goal, self._loader.render_prompt(skill, goal))
        self._context.active_skill = active
        self._context.skill_candidates.clear()
        await active.announce(self._bus, self._context.run_id)
        return ToolResult(content=f"Loaded Skill {name}. Its instructions are active for this run.")
