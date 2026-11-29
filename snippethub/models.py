"""Domain models and input validation."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from .errors import ValidationError

KINDS = ("code", "prompt", "email", "text")
KIND_LABELS = {"code": "💻 Code", "prompt": "🤖 Prompt", "email": "✉️ Email", "text": "📝 Text"}
VISIBILITIES = ("private", "team", "org")
VISIBILITY_LABELS = {"private": "🔒 Private", "team": "👥 Team", "org": "🏢 Organisation"}
LANGUAGES = (
    "python", "javascript", "typescript", "java", "c", "cpp", "csharp", "go", "rust", "ruby",
    "php", "swift", "kotlin", "sql", "html", "css", "json", "xml", "yaml", "markdown",
    "bash", "powershell", "dockerfile", "plaintext",
)  # fmt: skip
DEFAULT_LANGUAGE = "plaintext"

TITLE_MAX, DESCRIPTION_MAX, SUBJECT_MAX, BODY_MAX = 200, 2_000, 300, 200_000
TAG_MAX_LENGTH, TAGS_MAX_COUNT = 40, 20


def normalize_tags(raw: str | Iterable[str] | None) -> tuple[str, ...]:
    if raw is None:
        return ()
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    tags = tuple(dict.fromkeys(t.strip().lower() for t in items if t and t.strip()))
    if len(tags) > TAGS_MAX_COUNT:
        raise ValidationError(f"Use at most {TAGS_MAX_COUNT} tags.")
    if any(len(t) > TAG_MAX_LENGTH for t in tags):
        raise ValidationError(f"Each tag must be {TAG_MAX_LENGTH} characters or fewer.")
    return tags


@dataclass(frozen=True)
class AssetDraft:
    """Validated, normalised input for creating or editing an asset."""

    kind: str
    title: str
    body: str
    description: str = ""
    subject: str = ""
    language: str = DEFAULT_LANGUAGE
    tags: tuple[str, ...] = ()
    visibility: str = "private"
    team_id: int | None = None

    @classmethod
    def create(
        cls,
        *,
        kind: str,
        title: str,
        body: str,
        description: str = "",
        subject: str = "",
        language: str = DEFAULT_LANGUAGE,
        tags: str | Iterable[str] | None = None,
        visibility: str = "private",
        team_id: int | None = None,
    ) -> AssetDraft:
        title, description, subject = (
            (title or "").strip(),
            (description or "").strip(),
            (subject or "").strip(),
        )
        if kind not in KINDS:
            raise ValidationError(f"Unknown type: {kind!r}.")
        if not title:
            raise ValidationError("Title is required.")
        if not (body or "").strip():
            raise ValidationError("Content is required.")
        for label, value, limit in (
            ("Title", title, TITLE_MAX),
            ("Description", description, DESCRIPTION_MAX),
            ("Subject", subject, SUBJECT_MAX),
            ("Content", body, BODY_MAX),
        ):
            if len(value) > limit:
                raise ValidationError(f"{label} must be {limit:,} characters or fewer.")
        if visibility not in VISIBILITIES:
            raise ValidationError(f"Unknown visibility: {visibility!r}.")
        if visibility == "team" and team_id is None:
            raise ValidationError("Choose a team for team-visible content.")
        if kind == "code" and language not in LANGUAGES:
            raise ValidationError(f"Unsupported language: {language!r}.")
        return cls(
            kind=kind, title=title, body=body, description=description,
            subject=subject if kind == "email" else "",
            language=language if kind == "code" else DEFAULT_LANGUAGE,
            tags=normalize_tags(tags), visibility=visibility,
            team_id=team_id if visibility == "team" else None,
        )  # fmt: skip


def _split_tags(raw: str | None) -> tuple[str, ...]:
    return tuple(t.strip() for t in (raw or "").split(",") if t.strip())


@dataclass(frozen=True)
class Asset:
    id: int
    kind: str
    title: str
    description: str
    subject: str
    body: str
    language: str
    tags: tuple[str, ...]
    visibility: str
    team_id: int | None
    owner_id: int
    owner_name: str
    team_name: str | None
    approval_status: str
    version: int
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Asset:
        return cls(
            id=row["id"], kind=row["kind"], title=row["title"], description=row["description"],
            subject=row["subject"], body=row["body"], language=row["language"],
            tags=_split_tags(row["tags"]), visibility=row["visibility"], team_id=row["team_id"],
            owner_id=row["owner_id"], owner_name=row["owner_name"], team_name=row["team_name"],
            approval_status=row["approval_status"], version=row["version"],
            created_at=row["created_at"], updated_at=row["updated_at"],
        )  # fmt: skip


@dataclass(frozen=True)
class AssetVersion:
    version: int
    title: str
    description: str
    subject: str
    body: str
    language: str
    tags: tuple[str, ...]
    edited_by: str
    created_at: str
