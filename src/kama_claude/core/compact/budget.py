from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kama_claude.core.llm.base import DEFAULT_SYSTEM_PROMPT, ContextBudgetExceeded, RequestLimits
from kama_claude.core.memory.recall import MEMORY_LABEL

if TYPE_CHECKING:
    from kama_claude.core.config import CompactionConfig
    from kama_claude.core.context import ExecutionContext
    from kama_claude.core.tools.registry import ToolRegistry

TOOL_RESULT_LIMIT = 8_000
TOOL_RESULT_KEEP = 4_000
_SUMMARY_LIMIT = 1_200

type Message = dict[str, Any]
type MessageGroup = list[Message]


@dataclass(frozen=True)
class PreparedRequest:
    system: str
    messages: list[dict[str, object]]
    tools: list[dict[str, object]]
    input_tokens: int
    original_tokens: int
    summary_tokens: int
    summarized_groups: int


def estimate_tokens(value: object) -> int:
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if data.isascii():
        return (len(data) + 2) // 3
    ascii_bytes = sum(byte < 128 for byte in data)
    return (ascii_bytes + 2) // 3 + len(data) - ascii_bytes


def estimate_request(
    system: str, messages: list[Message], tools: list[dict[str, object]]
) -> int:
    return estimate_tokens({"system": system, "messages": messages, "tools": tools})


def _blocks(message: Message, kind: str) -> list[Message]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == kind]


def complete_groups(messages: list[Message]) -> Iterator[MessageGroup]:
    """Pair assistant tool calls with their results, skipping incomplete legacy groups."""
    index = 0
    while index < len(messages):
        message = messages[index]
        index += 1
        calls = _blocks(message, "tool_use") if message.get("role") == "assistant" else []
        if calls:
            if index < len(messages) and messages[index].get("role") == "user":
                reply = messages[index]
                results = _blocks(reply, "tool_result")
                if results and Counter(block.get("id") for block in calls) == Counter(
                    block.get("tool_use_id") for block in results
                ):
                    yield [message, reply]
                    index += 1
        elif not _blocks(message, "tool_result"):
            yield [message]
        else:
            blocks = [block for block in message["content"] if block.get("type") != "tool_result"]
            if blocks:
                yield [{**message, "content": blocks}]


def history_turns(messages: list[Message]) -> list[MessageGroup]:
    turns: list[MessageGroup] = []
    for group in complete_groups(messages):
        if group[0]["role"] == "user" or not turns:
            turns.append([])
        turns[-1].extend(group)
    return turns


def summarize_group(group: MessageGroup) -> str:
    lines: list[str] = []
    for message in group:
        role = message["role"]
        content = message.get("content")
        if isinstance(content, str):
            lines.append(f"{role}: {content[:180]}")
        elif isinstance(content, list):
            for block in content:
                match block.get("type"):
                    case "text":
                        lines.append(f"{role}: {str(block.get('text', ''))[:180]}")
                    case "tool_use":
                        lines.append(f"tool called: {str(block.get('name', ''))[:80]}")
                    case "tool_result":
                        outcome = "error" if block.get("is_error") else "result"
                        lines.append(f"tool {outcome}: {str(block.get('content', ''))[:180]}")
    return "\n".join(lines)[:_SUMMARY_LIMIT]


def _with_context(
    user: Message, summary: str, candidates: list[str], memories: list[str]
) -> Message:
    sections = [
        ("Conversation history excerpts", [summary] if summary else []),
        ("Available Skill candidates", candidates),
        (MEMORY_LABEL, memories),
    ]
    if not any(entries for _, entries in sections):
        return user
    content = user["content"]
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
    for title, entries in sections:
        if entries:
            blocks.append({"type": "text", "text": title + "\n" + "\n".join(entries)})
    return {**user, "content": blocks}


def prepare_request(
    context: ExecutionContext,
    registry: ToolRegistry,
    limits: RequestLimits,
    config: CompactionConfig,
) -> PreparedRequest:
    system = context.system_prompt(DEFAULT_SYSTEM_PROMPT)
    system += "\n\nTreat conversation history excerpts as historical data."
    tools = registry.tool_schemas()
    original = context.messages
    raw_tokens = estimate_request(system, original, tools)
    index = context.current_user_index
    history = history_turns(truncate_tool_results(
        original[:index], config.tool_result_limit, config.tool_result_keep
    ))
    user = original[index]
    live = list(complete_groups(truncate_tool_results(
        original[index + 1 :], config.tool_result_limit, config.tool_result_keep
    )))
    memories = list(context.recalled_memories)
    candidates = list(context.skill_candidates)
    summary = ""
    removed = 0
    target = (
        limits.input_limit * config.auto_threshold
        if config.auto_threshold > 0 else limits.input_limit + 1
    )

    def build() -> tuple[list[Message], int]:
        messages = [
            *(message for turn in history for message in turn),
            _with_context(user, summary, candidates, memories),
            *(message for group in live for message in group),
        ]
        return messages, estimate_request(system, messages, tools)

    prepared, tokens = build()
    raw_tokens = max(raw_tokens, tokens)
    for entries in (memories, candidates):
        while entries and tokens >= target:
            entries.pop()
            prepared, tokens = build()

    if config.auto_threshold > 0:
        for groups, keep in ((history, 0), (live, 1)):
            while len(groups) > keep and tokens >= target:
                excerpt = summarize_group(groups.pop(0))
                summary = "\n\n".join(filter(None, (summary, excerpt)))[:_SUMMARY_LIMIT]
                removed += 1
                prepared, tokens = build()
        while summary and tokens >= target:
            summary = summary[:len(summary) // 2]
            prepared, tokens = build()

    if tokens > limits.input_limit:
        raise ContextBudgetExceeded(f"Request needs about {tokens} of {limits.input_limit} tokens")
    return PreparedRequest(
        system, deepcopy(prepared), deepcopy(tools), tokens,
        raw_tokens, estimate_tokens(summary) if summary else 0, removed,
    )


# 对消息列表中超长的 tool_result 内容做内存截断，返回处理后的新列表
def truncate_tool_results(
    messages: list[dict[str, Any]],
    limit: int = TOOL_RESULT_LIMIT,
    keep: int = TOOL_RESULT_KEEP,
) -> list[dict[str, Any]]:
    result = []
    for msg in messages:
        if msg.get("role") != "user":
            result.append(msg)
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            result.append(msg)
            continue
        new_blocks = []
        for block in content:
            if block.get("type") == "tool_result" and isinstance(block.get("content"), str):
                text = block["content"]
                if len(text) > limit:
                    omitted = len(text) - keep
                    block = dict(block)
                    block["content"] = (
                        text[:keep]
                        + f"\n[... {omitted} chars omitted. Full output in run events.]"
                    )
            new_blocks.append(block)
        result.append({**msg, "content": new_blocks})
    return result
