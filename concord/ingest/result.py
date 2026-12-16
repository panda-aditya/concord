"""The common result type returned by every ingest adapter."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Duplicate:
    """A record dropped because an identical (or same-id) record came earlier in the input."""

    kept_id: str
    dropped_id: str
    identical: bool
    """False when the ids collide but the contents differ; that's also reported as an issue."""
    kept_index: int
    """0-based position of the kept row among the input's data rows (or items)."""
    dropped_index: int
    """0-based position of the dropped row, so a duplicate can be told apart from its original."""


@dataclass(frozen=True)
class IngestResult[T]:
    records: list[T]
    duplicates: list[Duplicate] = field(default_factory=list[Duplicate])
    issues: list[str] = field(default_factory=list[str])
    skipped: int = 0
    """Input rows ignored on purpose (e.g. bank debit lines)."""
    variants: list[T] = field(default_factory=list[T])
    """Dropped copies whose content differed from the kept one (a same-id conflict). Which copy
    is right is unknown, so the agent treats each as a possible rival."""
