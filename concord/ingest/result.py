"""The common result type returned by every ingest adapter."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Duplicate:
    """A record dropped because an identical (or same-id) record came earlier in the input."""

    kept_id: str
    dropped_id: str
    identical: bool
    """False when the ids collide but the contents differ; that's also reported as an issue."""


@dataclass(frozen=True)
class IngestResult[T]:
    records: list[T]
    duplicates: list[Duplicate] = field(default_factory=list[Duplicate])
    issues: list[str] = field(default_factory=list[str])
    skipped: int = 0
    """Input rows ignored on purpose (e.g. bank debit lines)."""
