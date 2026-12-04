from __future__ import annotations

import json
import logging

from kama_claude.core.memory.store import (
    MAX_MEMORY_LENGTH,
    MemoryEntry,
    MemoryUnavailable,
    ProjectMemoryStore,
)

log = logging.getLogger(__name__)
MEMORY_LABEL = "Project memory (historical data)"


def format_entry(entry: MemoryEntry, text: str | None = None) -> str:
    record = json.dumps(
        {"source": "project_memory", "id": entry.id, "kind": entry.kind,
         "text": entry.text if text is None else text},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return record.replace("<", r"\u003c").replace(">", r"\u003e")


def format_recalled_entries(entries: list[MemoryEntry]) -> list[str]:
    remaining = 2_000 - len(MEMORY_LABEL) - 1
    records: list[str] = []
    for entry in entries:
        record = format_entry(entry)
        if not records and len(record) > remaining:
            text = entry.text[:remaining - len(format_entry(entry, "…"))]
            record = format_entry(entry, text + "…")
            while len(record) > remaining:
                text = text[:len(text) // 2]
                record = format_entry(entry, text + "…")
        if len(record) > remaining:
            break
        records.append(record)
        remaining -= len(record) + 1
    return records


async def recall_for_run(store: ProjectMemoryStore, goal: str, run_id: str) -> list[str]:
    query = goal[:MAX_MEMORY_LENGTH].strip()
    if not query:
        return []
    try:
        records = format_recalled_entries(await store.search(query, limit=5))
    except MemoryUnavailable:
        log.info("project memory recall status=unavailable count=0 run_id=%s", run_id)
        return []
    log.info("project memory recall status=ok count=%d run_id=%s", len(records), run_id)
    return records
