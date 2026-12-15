"""Ground truth emitted alongside every synthetic dataset (`truth.json`)."""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from concord.models import ExceptionCategory, Loop, RecordRef


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TruthMatch(_Frozen):
    """Records that truly belong together and balance exactly."""

    id: str
    loop: Loop
    members: tuple[RecordRef, ...]


class TruthException(_Frozen):
    """Records that must not be auto-matched as reconciled, with the reason."""

    id: str
    loop: Loop
    category: ExceptionCategory
    records: tuple[RecordRef, ...]
    amount_at_risk: int = Field(ge=0, strict=True)
    note: str = ""


class TruthDuplicate(_Frozen):
    """A duplicated export row. Ingest must drop it; it must never be matched.

    For ledger and recon rows the copy has the same id as the original, so the 0-based row
    positions in the export (`index`, `duplicate_of_index`) are what tell them apart.
    """

    record: RecordRef
    index: int = Field(ge=0, strict=True)
    duplicate_of: RecordRef
    duplicate_of_index: int = Field(ge=0, strict=True)


class TruthMeta(_Frozen):
    preset: str
    seed: int
    n_orders: int
    generator_version: str
    config_hash: str
    as_of: date | None
    """Snapshot day of the exports (IST); None when the dataset has no cutoff."""


class Truth(_Frozen):
    meta: TruthMeta
    matches: tuple[TruthMatch, ...]
    exceptions: tuple[TruthException, ...]
    duplicates: tuple[TruthDuplicate, ...]
