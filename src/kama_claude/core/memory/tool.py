from __future__ import annotations

from pydantic import BaseModel

from kama_claude.core.bus.commands import MemoryText
from kama_claude.core.memory.recall import MEMORY_LABEL, format_entry
from kama_claude.core.memory.store import MemoryUnavailable, ProjectMemoryStore
from kama_claude.core.tools.base import BaseTool, ToolResult


class SearchMemoryParams(BaseModel):
    query: MemoryText


class SearchMemoryTool(BaseTool):
    name = "search_memory"
    description = "Search the current project's saved memory for relevant historical facts."
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Terms to match against project memory"}
        },
        "required": ["query"],
    }
    params_model = SearchMemoryParams

    def __init__(self, store: ProjectMemoryStore) -> None:
        self._store = store

    async def invoke(self, params: dict[str, object]) -> ToolResult:
        query = SearchMemoryParams.model_validate(params).query
        try:
            entries = await self._store.search(query)
        except MemoryUnavailable as exc:
            return ToolResult(content=str(exc), is_error=True)
        if not entries:
            return ToolResult(content="No matching project memories.")
        return ToolResult(
            content="\n".join([MEMORY_LABEL, *(format_entry(entry) for entry in entries)])
        )
