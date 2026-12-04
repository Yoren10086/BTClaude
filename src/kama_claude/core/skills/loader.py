from __future__ import annotations

import csv
import io
import re
from codecs import BOM_UTF8
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from kama_claude.core.lexical import lexical_terms, normalized_text

_NAME = re.compile(r"[^\W_]+(?:[-_][^\W_]+)*", re.UNICODE)
_BODY_LIMIT = 8_000
_HEADER_LIMIT = 16_000


class SkillLoadError(ValueError):
    pass


@dataclass(frozen=True)
class SkillMetadata:
    name: str
    description: str
    tags: tuple[str, ...] = ()


@dataclass
class Skill:
    name: str
    description: str
    system_prompt_template: str
    allowed_tools: list[str] = field(default_factory=list)
    tags: tuple[str, ...] = ()


def _scalar(value: str) -> str:
    return value.strip().strip('"').strip("'")


def _read_header(file: BinaryIO) -> dict[str, list[str]]:
    if file.readline(256).removeprefix(BOM_UTF8).strip() != b"---":
        file.seek(0)
        return {}

    fields: dict[str, list[str]] = {}
    key = ""
    read = 0
    while raw_line := file.readline(_HEADER_LIMIT + 1):
        read += len(raw_line)
        if read > _HEADER_LIMIT:
            break
        line = raw_line.decode("utf-8")
        if line.strip() == "---":
            return fields
        if line[:1].isspace() or line.startswith("- "):
            if key:
                fields[key].append(line.strip())
        else:
            name, sep, value = line.partition(":")
            key = name.strip() if sep else ""
            if key:
                fields[key] = [value.strip()]
    raise SkillLoadError("Malformed or oversized Skill frontmatter")


def _description(fields: dict[str, list[str]]) -> str:
    head, *rest = fields.get("description", [""])
    if head in (">", "|"):
        return (" " if head == ">" else "\n").join(rest)
    return _scalar(head)


def _list_field(fields: dict[str, list[str]], name: str) -> tuple[str, ...]:
    head, *rest = fields.get(name, [""])
    if head.startswith("[") and head.endswith("]"):
        return tuple(item for part in next(csv.reader([head[1:-1]]), [])
                     if (item := _scalar(part)))
    if head:
        return (_scalar(head),)
    return tuple(_scalar(line[2:]) for line in rest if line.startswith("- "))


def _parse_skill_file(path: Path, name: str | None = None) -> Skill:
    with path.open("rb") as file:
        fields = _read_header(file)
        with io.TextIOWrapper(file, encoding="utf-8-sig") as body_file:
            body = body_file.read(_BODY_LIMIT + 1)
        if len(body) > _BODY_LIMIT:
            raise SkillLoadError("Skill body exceeds 8,000 characters")
    return Skill(
        name=name or _scalar(fields.get("name", [path.stem])[0]),
        description=_description(fields),
        system_prompt_template=body.strip(),
        allowed_tools=list(_list_field(fields, "allowed_tools")),
        tags=_list_field(fields, "tags"),
    )


class SkillLoader:
    _BUILTIN_DIR = Path(__file__).parent / "builtin"

    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self._roots = (
            self.workspace_root / ".kama" / "skills",
            Path("~/.kama/skills").expanduser(),
            self._BUILTIN_DIR,
        )

    def _find(self, name: str) -> Path:
        if not _NAME.fullmatch(name):
            raise SkillLoadError("Invalid Skill name")
        for root in self._roots:
            for path in (root / f"{name}.md", root / name / "SKILL.md"):
                if path.exists():
                    resolved = path.resolve()
                    if not resolved.is_relative_to(root.resolve()) or not resolved.is_file():
                        raise SkillLoadError("Skill file must stay inside its Skill directory")
                    return resolved
        raise SkillLoadError(f"Unknown Skill: {name}")

    def load(self, name: str) -> Skill:
        try:
            return _parse_skill_file(self._find(name), name)
        except (OSError, RuntimeError, UnicodeError, csv.Error) as exc:
            raise SkillLoadError("Unable to read Skill file") from exc

    def resolve(self, name: str) -> Skill | None:
        try:
            return self.load(name)
        except SkillLoadError:
            return None

    def catalog(self) -> list[SkillMetadata]:
        names: set[str] = set()
        for root in self._roots:
            names.update(path.stem for path in root.glob("*.md"))
            names.update(path.parent.name for path in root.glob("*/SKILL.md"))

        skills = []
        seen: set[Path] = set()
        for name in sorted(names):
            try:
                path = self._find(name)
                if path in seen:
                    continue
                with path.open("rb") as file:
                    fields = _read_header(file)
                seen.add(path)
                skills.append(
                    SkillMetadata(name, _description(fields), _list_field(fields, "tags"))
                )
            except (SkillLoadError, OSError, RuntimeError, UnicodeError, csv.Error):
                continue
        return skills

    def list_all(self) -> list[str]:
        return [skill.name for skill in self.catalog()]

    def list_all_skills(self) -> list[Skill]:
        return [skill for name in self.list_all() if (skill := self.resolve(name)) is not None]

    def match(self, query: str, limit: int = 5) -> list[SkillMetadata]:
        normalized = normalized_text(query)
        terms = lexical_terms(query)
        if not terms or limit < 1:
            return []
        ranked = []
        for skill in self.catalog():
            name = re.escape(normalized_text(skill.name))
            score = (
                bool(re.search(rf"(?<![a-z0-9_]){name}(?![a-z0-9_])", normalized)),
                len(terms & lexical_terms(skill.name)),
                len(terms & lexical_terms(" ".join(skill.tags))),
                len(terms & lexical_terms(skill.description)),
            )
            if any(score):
                ranked.append((score, skill))
        ranked.sort(key=lambda item: (*(-value for value in item[0]), item[1].name))
        return [skill for _, skill in ranked[:limit]]

    def render_prompt(self, skill: Skill, arguments: str) -> str:
        return skill.system_prompt_template.replace("$ARGUMENTS", arguments)
