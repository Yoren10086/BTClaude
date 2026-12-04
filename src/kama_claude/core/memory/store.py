from __future__ import annotations

import asyncio
import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from operator import itemgetter
from pathlib import Path
from typing import Literal, get_args

from kama_claude.core.lexical import lexical_terms, normalized_text

MemoryKind = Literal["fact", "preference", "constraint", "decision"]
MAX_MEMORY_LENGTH = 4_000
_PROJECT_QUOTA = 1_000
_SCHEMA_VERSION = 1
_ENTRY_FIELDS = "id, text, kind, created_at, updated_at"


class MemoryUnavailable(RuntimeError):
    pass


class MemoryQuotaExceeded(ValueError):
    pass


@dataclass(frozen=True)
class MemoryEntry:
    id: int
    text: str
    kind: MemoryKind
    created_at: str
    updated_at: str


type MemoryEntries = list[MemoryEntry]


class ProjectMemoryStore:
    def __init__(self, workspace_root: Path, db_path: Path | None = None) -> None:
        self._scope = os.path.normcase(str(workspace_root.resolve()))
        self._db_path = db_path or Path("~/.kama/memory.sqlite3").expanduser()
        self._init_lock = asyncio.Lock()
        self._initialized = False

    async def initialize(self) -> None:
        async with self._init_lock:
            if not self._initialized:
                await self._run(self._migrate)
                self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db_path, timeout=1.0)

    async def _run[T](self, operation: Callable[[], T]) -> T:
        try:
            return await asyncio.wait_for(asyncio.to_thread(operation), timeout=3.0)
        except (sqlite3.Error, OSError, TimeoutError) as exc:
            raise MemoryUnavailable("Project memory is unavailable. Retry shortly.") from exc

    def _migrate(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > _SCHEMA_VERSION:
                raise MemoryUnavailable("Project memory database uses a newer schema.")
            if version == 0:
                db.execute("""
                    CREATE TABLE memory_entries (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        project_scope TEXT NOT NULL,
                        text TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        content_key TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        UNIQUE (project_scope, content_key)
                    )
                """)
                db.execute("""
                    CREATE INDEX memory_entries_recent
                    ON memory_entries(project_scope, updated_at DESC, id DESC)
                """)
                db.execute("PRAGMA user_version = 1")

    async def remember(self, text: str, kind: MemoryKind = "fact") -> MemoryEntry:
        text = text.strip()
        if not 1 <= len(text) <= MAX_MEMORY_LENGTH:
            raise ValueError("Memory text must contain 1 to 4,000 characters.")
        if kind not in get_args(MemoryKind):
            raise ValueError("Invalid memory kind.")
        await self.initialize()
        return await self._run(partial(self._remember, text, kind))

    def _remember(self, text: str, kind: MemoryKind) -> MemoryEntry:
        key = normalized_text(text)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(UTC).isoformat(timespec="microseconds")
            existing = db.execute(
                "SELECT id FROM memory_entries WHERE project_scope = ? AND content_key = ?",
                (self._scope, key),
            ).fetchone()
            if existing is None:
                count = db.execute(
                    "SELECT count(*) FROM memory_entries WHERE project_scope = ?", (self._scope,)
                ).fetchone()[0]
                if count >= _PROJECT_QUOTA:
                    raise MemoryQuotaExceeded("Project has 1,000 memories. Delete one and retry.")
            row = db.execute(
                f"""
                INSERT INTO memory_entries (project_scope, text, kind, content_key,
                                            created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_scope, content_key) DO UPDATE SET
                    text = excluded.text, kind = excluded.kind, updated_at = excluded.updated_at
                RETURNING {_ENTRY_FIELDS}
                """,
                (self._scope, text, kind, key, now, now),
            ).fetchone()
            return MemoryEntry(*row)

    async def list(self, limit: int = 20) -> MemoryEntries:
        self._validate_limit(limit)
        await self.initialize()
        return await self._run(partial(self._list, limit))

    def _list(self, limit: int) -> MemoryEntries:
        with closing(self._connect()) as db:
            rows = db.execute(
                f"SELECT {_ENTRY_FIELDS} FROM memory_entries WHERE project_scope = ? "
                "ORDER BY updated_at DESC, id DESC LIMIT ?",
                (self._scope, limit),
            )
            return [MemoryEntry(*row) for row in rows]

    async def search(self, query: str, limit: int = 10) -> MemoryEntries:
        query = query.strip()
        if not 1 <= len(query) <= MAX_MEMORY_LENGTH:
            raise ValueError("Memory query must contain 1 to 4,000 characters.")
        self._validate_limit(limit)
        terms = lexical_terms(query)
        if not terms:
            return []
        await self.initialize()
        return await self._run(partial(self._search, normalized_text(query), terms, limit))

    def _search(self, query: str, terms: set[str], limit: int) -> MemoryEntries:
        hits = []
        for entry in self._list(_PROJECT_QUOTA):
            normalized = normalized_text(entry.text)
            overlap = len(terms & lexical_terms(normalized))
            if overlap:
                hits.append(((overlap, query in normalized, entry.updated_at, entry.id), entry))
        hits.sort(key=itemgetter(0), reverse=True)
        return [entry for _, entry in hits[:limit]]

    async def forget(self, entry_id: int) -> bool:
        if type(entry_id) is not int or not 1 <= entry_id <= 2**63 - 1:
            raise ValueError("Invalid memory ID.")
        await self.initialize()
        return await self._run(partial(self._forget, entry_id))

    def _forget(self, entry_id: int) -> bool:
        with closing(self._connect()) as db, db:
            cursor = db.execute(
                "DELETE FROM memory_entries WHERE project_scope = ? AND id = ?",
                (self._scope, entry_id),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _validate_limit(limit: int) -> None:
        if type(limit) is not int or not 1 <= limit <= _PROJECT_QUOTA:
            raise ValueError("Memory result limit must be between 1 and 1,000.")
