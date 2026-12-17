"""SQLite results store (one file, easy to demo). Postgres would be a second `ResultsStore`.

Runs are immutable: saving a run id that already exists with different content is an error,
and saving the same content again is a no-op. Matches, exceptions and gate rejects are stored as
canonical JSON next to the columns the dashboard filters on.

The audit log lives in the same file (`audit_events`). Triggers refuse UPDATE and DELETE on it,
and each run's events form a hash chain (`concord.audit`), so an edit made by going around the
triggers is still detected. A run's input files are kept as content-addressed blobs, so replay
needs nothing but this file.

`run_extras` holds what the dashboard shows but a run's result and log don't: when it was
recorded, how long it took on the machine that recorded it, and the dataset's ground truth (a
blob) when there is one, for precision. None of it is part of the result or the hash chain, since
none of it is deterministic or known to the matcher.
"""

import hashlib
import json
import sqlite3
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from concord.match.pipeline import MatchResult
from concord.models import Actor, AuditEvent

SCHEMA_VERSION = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    matcher_version TEXT NOT NULL,
    code_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    inputs_fingerprint TEXT NOT NULL,
    label TEXT NOT NULL,
    result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS matches (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    id TEXT NOT NULL,
    loop TEXT NOT NULL,
    stage TEXT NOT NULL,
    rule TEXT NOT NULL,
    confidence_bps INTEGER NOT NULL,
    proposal_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS match_members (
    run_id TEXT NOT NULL,
    match_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    PRIMARY KEY (run_id, kind, record_id)
);
CREATE TABLE IF NOT EXISTS exceptions (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    id TEXT NOT NULL,
    loop TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    amount_at_risk INTEGER NOT NULL,
    exception_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
"""

_AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL CHECK (seq >= 0),
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
) STRICT, WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_events_append_only BEFORE INSERT ON audit_events
WHEN NEW.seq IS NOT COALESCE(
        (SELECT MAX(seq) FROM audit_events WHERE run_id = NEW.run_id), -1) + 1
    OR NEW.prev_hash IS NOT COALESCE(
        (SELECT hash FROM audit_events WHERE run_id = NEW.run_id AND seq = NEW.seq - 1),
        '0000000000000000000000000000000000000000000000000000000000000000')
BEGIN SELECT RAISE(ABORT, 'audit events can only be added at the end of their run'); END;
CREATE TABLE IF NOT EXISTS blobs (
    sha256 TEXT PRIMARY KEY,
    content BLOB NOT NULL
);
"""

_EXTRAS_SCHEMA = """
CREATE TABLE IF NOT EXISTS run_extras (
    run_id TEXT PRIMARY KEY,
    recorded_at TEXT NOT NULL,
    elapsed_ms INTEGER CHECK (elapsed_ms IS NULL OR elapsed_ms >= 0),
    truth_sha256 TEXT REFERENCES blobs(sha256)
) STRICT;
"""

_MIGRATIONS = {"1": _AUDIT_SCHEMA, "2": _EXTRAS_SCHEMA}
"""Schema version, exactly as stored -> the script that upgrades a store from it to the next
version."""

GENESIS = "0" * 64
"""What a run's first audit event follows (the same value as in the trigger above)."""


@dataclass(frozen=True)
class RunExtras:
    recorded_at: datetime
    elapsed_ms: int | None
    truth_sha256: str | None


class ResultsStore(Protocol):
    def save_run(self, result: MatchResult, label: str = "") -> None: ...

    def load_run(self, run_id: str) -> MatchResult: ...

    def list_runs(self) -> list[tuple[str, str]]:
        """`(run_id, label)` pairs, sorted by run id."""
        ...


class SqliteStore:
    def __init__(self, path: Path | str, *, read_only: bool = False) -> None:
        """Open (creating or upgrading if needed) the store at `path`.

        With `read_only`, the file is opened in SQLite's read-only mode and never created,
        upgraded or written: an older store is read as it is (a version-2 store simply has no
        run extras), and anything that isn't a Concord store is refused.
        """
        self.path = str(path)
        self.read_only = read_only
        if self.path in ("", ":memory:") or self.path.startswith("file:"):
            # Each operation opens its own connection, so an in-memory database would vanish
            # between calls.
            raise ValueError("SqliteStore needs a file path")
        if read_only:
            self._uri = Path(self.path).resolve().as_uri() + "?mode=ro"
            db = self._open()
            try:
                row = self._schema_version(db)
            finally:
                db.close()
            if row is None or row[0] not in {*_MIGRATIONS, str(SCHEMA_VERSION)}:
                found = "no schema version" if row is None else f"schema version {row[0]}"
                raise ValueError(f"{self.path}: not a Concord results store ({found})")
            self.schema_version = int(row[0])
            return
        self.schema_version = SCHEMA_VERSION
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            row = self._schema_version(db)
            if row is None:
                # A new file: create the schema. executescript manages its own transaction;
                # the statements are idempotent. An existing store at the current version is
                # only read here, so opening one never waits on another process's write.
                db.executescript(_SCHEMA + _AUDIT_SCHEMA + _EXTRAS_SCHEMA)
                db.execute(
                    "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
                row = self._schema_version(db)
            while row is not None and row[0] in _MIGRATIONS:
                version = row[0]
                db.executescript(_MIGRATIONS[version])
                db.execute(
                    "UPDATE meta SET value = ? WHERE key = 'schema_version' AND value = ?",
                    (str(int(version) + 1), version),
                )
                row = self._schema_version(db)
                if row is not None and row[0] == version:
                    raise ValueError(f"{self.path}: upgrading schema version {version} failed")
        finally:
            db.close()
        if row is None:
            raise ValueError(f"{self.path}: no schema version")
        if row[0] != str(SCHEMA_VERSION):
            raise ValueError(f"{self.path}: schema version {row[0]}, expected {SCHEMA_VERSION}")

    @staticmethod
    def _schema_version(db: sqlite3.Connection) -> tuple[str] | None:
        try:
            return db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        except sqlite3.OperationalError:  # no meta table yet
            return None

    def _open(self) -> sqlite3.Connection:
        if self.read_only:
            return sqlite3.connect(self._uri, uri=True, timeout=30, isolation_level=None)
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    @contextmanager
    def _connect(self, *, write: bool = False) -> Generator[sqlite3.Connection]:
        if write and self.read_only:
            raise PermissionError(f"{self.path} is open read-only")
        db = self._open()
        try:
            db.execute("PRAGMA foreign_keys = ON")
            if not write:
                yield db
                return
            # BEGIN IMMEDIATE takes the write lock up front, so two writers saving the same run
            # can't both see it absent and then collide on insert.
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if db.in_transaction:  # SQLite may already have rolled back on its own
                    db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    def save_run(self, result: MatchResult, label: str = "") -> None:
        with self._connect(write=True) as db:
            self._save_run(db, result, label)

    def _save_run(self, db: sqlite3.Connection, result: MatchResult, label: str) -> None:
        payload = result.model_dump_json()
        existing = db.execute(
            "SELECT result_json FROM runs WHERE run_id = ?", (result.run_id,)
        ).fetchone()
        if existing is not None:
            # Compare as parsed results, so a run stored by an older version (without a
            # field added since, at its default) still counts as the same run.
            if MatchResult.model_validate_json(existing[0]).model_dump_json() != payload:
                raise ValueError(f"run {result.run_id} already stored with different content")
            return
        db.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                result.run_id,
                result.matcher_version,
                result.code_version,
                result.config_hash,
                result.inputs_fingerprint,
                label,
                payload,
            ),
        )
        db.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    result.run_id,
                    p.id,
                    p.loop.value,
                    p.stage.value,
                    p.rule,
                    p.confidence_bps,
                    p.model_dump_json(),
                )
                for p in result.accepted
            ],
        )
        db.executemany(
            "INSERT INTO match_members VALUES (?, ?, ?, ?)",
            [(result.run_id, p.id, m.kind.value, m.id) for p in result.accepted for m in p.members],
        )
        db.executemany(
            "INSERT INTO exceptions VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    result.run_id,
                    x.id,
                    x.loop.value,
                    x.category.value,
                    x.status.value,
                    x.amount_at_risk,
                    x.model_dump_json(),
                )
                for x in result.exceptions
            ],
        )

    def load_run(self, run_id: str) -> MatchResult:
        with self._connect() as db:
            row = db.execute("SELECT result_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return MatchResult.model_validate_json(row[0])

    def list_runs(self) -> list[tuple[str, str]]:
        with self._connect() as db:
            rows = db.execute("SELECT run_id, label FROM runs ORDER BY run_id").fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]

    def match_for(self, run_id: str, kind: str, record_id: str) -> str | None:
        """Id of the accepted match a record belongs to in a run, if any."""
        with self._connect() as db:
            row = db.execute(
                "SELECT match_id FROM match_members WHERE run_id = ? AND kind = ? "
                "AND record_id = ?",
                (run_id, kind, record_id),
            ).fetchone()
        return None if row is None else str(row[0])

    # -- audit log ------------------------------------------------------------------------

    def append_events(
        self, run_id: str, build: Callable[[AuditEvent | None], list[AuditEvent]]
    ) -> list[AuditEvent]:
        """Add events to the end of a run's chain. `build` gets the run's last event (None if
        it has none yet) and returns the events to add; reading the end of the chain and
        writing the new events happen in one transaction, so two writers can't both build on
        the same end. Returns the events written."""
        with self._connect(write=True) as db:
            return self._append(db, run_id, build)

    def record(
        self,
        result: MatchResult,
        label: str,
        build: Callable[[AuditEvent | None], list[AuditEvent]],
        blobs: Sequence[bytes] = (),
        same: Callable[[list[AuditEvent]], bool] = lambda _existing: True,
    ) -> list[AuditEvent]:
        """Save a run's inputs (`blobs`), its result and, if it has no audit log yet, its
        first events, all in one transaction: a reader never sees a result without its log.
        If the run already has a log, `same(existing)` decides: True writes nothing and
        returns the existing events; False rolls everything back and raises ValueError.
        Returns [] when `build`'s events were written; they must not be empty."""
        with self._connect(write=True) as db:
            existing = self._events(db, result.run_id)
            if existing:
                if not same(existing):
                    raise ValueError(f"run {result.run_id} is already recorded differently")
                self._save_run(db, result, label)
                return existing
            for content in blobs:
                db.execute(
                    "INSERT OR IGNORE INTO blobs VALUES (?, ?)",
                    (hashlib.sha256(content).hexdigest(), content),
                )
            self._save_run(db, result, label)
            # A result saved earlier without a log (by `save_run`) may be in an older form of
            # the same content. The log about to seal it records the current form's hash, so
            # store that form; nothing has vouched for the old bytes.
            db.execute(
                "UPDATE runs SET result_json = ? WHERE run_id = ?",
                (result.model_dump_json(), result.run_id),
            )
            if not self._append(db, result.run_id, build):
                raise ValueError(f"run {result.run_id}: a recording needs at least one event")
            return []

    def _append(
        self,
        db: sqlite3.Connection,
        run_id: str,
        build: Callable[[AuditEvent | None], list[AuditEvent]],
    ) -> list[AuditEvent]:
        row = db.execute("SELECT MAX(seq) FROM audit_events WHERE run_id = ?", (run_id,)).fetchone()
        last = None if row[0] is None else self._events(db, run_id, since=int(row[0]))[0]
        events = build(last)
        seq, head = (-1, GENESIS) if last is None else (last.seq, last.hash)
        for event in events:
            if event.run_id != run_id or event.seq != seq + 1 or event.prev_hash != head:
                raise ValueError(
                    f"event {event.seq} of run {event.run_id} doesn't follow event {seq}"
                )
            db.execute(
                "INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.run_id,
                    event.seq,
                    event.ts.isoformat(),
                    event.actor.value,
                    event.action,
                    canonical_json(event.payload),
                    event.prev_hash,
                    event.hash,
                ),
            )
            seq, head = event.seq, event.hash
        return events

    def events(self, run_id: str) -> list[AuditEvent]:
        """A run's audit events, in order. Payloads are read back exactly as stored. Raises
        `CorruptEventError` naming the first row that isn't a well-formed event."""
        if self.schema_version < 2:  # a read-only version-1 store has no audit log
            return []
        with self._connect() as db:
            return self._events(db, run_id)

    @staticmethod
    def _events(db: sqlite3.Connection, run_id: str, since: int = 0) -> list[AuditEvent]:
        rows = db.execute(
            "SELECT seq, ts, actor, action, payload_json, prev_hash, hash FROM audit_events "
            "WHERE run_id = ? AND seq >= ? ORDER BY seq",
            (run_id, since),
        ).fetchall()
        return [_event(run_id, r) for r in rows]

    def audited_runs(self) -> list[str]:
        if self.schema_version < 2:  # a read-only version-1 store has no audit log
            return []
        with self._connect() as db:
            rows = db.execute("SELECT DISTINCT run_id FROM audit_events ORDER BY run_id").fetchall()
        return [str(r[0]) for r in rows]

    def put_blob(self, content: bytes) -> str:
        """Store bytes under their SHA-256 (a no-op if already there); returns the hash."""
        digest = hashlib.sha256(content).hexdigest()
        with self._connect(write=True) as db:
            db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?)", (digest, content))
        return digest

    def get_blob(self, digest: str) -> bytes:
        with self._connect() as db:
            row = db.execute("SELECT content FROM blobs WHERE sha256 = ?", (digest,)).fetchone()
        if row is None:
            raise KeyError(digest)
        content = bytes(row[0])
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"blob {digest[:12]} doesn't match its hash")
        return content

    def save_extras(
        self,
        run_id: str,
        recorded_at: datetime,
        elapsed_ms: int | None = None,
        truth_json: str | None = None,
    ) -> None:
        """Keep a run's side data. The first recording wins; saving again changes nothing."""
        if elapsed_ms is not None and elapsed_ms < 0:
            raise ValueError("elapsed_ms must not be negative")
        with self._connect(write=True) as db:
            if db.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone() is None:
                raise KeyError(run_id)
            seen = "SELECT 1 FROM run_extras WHERE run_id = ?"
            if db.execute(seen, (run_id,)).fetchone() is not None:
                return  # the first recording wins, and nothing of this one is kept
            truth = None
            if truth_json is not None:
                content = truth_json.encode("utf-8")
                truth = hashlib.sha256(content).hexdigest()
                db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?)", (truth, content))
            db.execute(
                "INSERT INTO run_extras VALUES (?, ?, ?, ?)",
                (run_id, recorded_at.isoformat(), elapsed_ms, truth),
            )

    def extras(self, run_id: str) -> RunExtras | None:
        if self.schema_version < 3:  # a read-only older store has no extras table
            return None
        with self._connect() as db:
            row = db.execute(
                "SELECT recorded_at, elapsed_ms, truth_sha256 FROM run_extras WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        recorded_at, elapsed_ms, truth = row
        return RunExtras(
            recorded_at=datetime.fromisoformat(str(recorded_at)),
            elapsed_ms=None if elapsed_ms is None else int(elapsed_ms),
            truth_sha256=None if truth is None else str(truth),
        )

    def result_json(self, run_id: str) -> str:
        """A run's result exactly as stored (for byte comparison)."""
        with self._connect() as db:
            row = db.execute("SELECT result_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return str(row[0])

    def run_fingerprint(self, run_id: str) -> str:
        """A hash of everything a run is read back from: its label, its stored result, the
        first event of its log (which names its inputs) and its extras. It changes whenever
        any of them does, so a reader can cache what it built from them. Raises KeyError for
        an unknown run."""
        with self._connect() as db:
            row = db.execute(
                "SELECT label, result_json FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if row is None:
                raise KeyError(run_id)
            parts = [str(row[0]), hashlib.sha256(str(row[1]).encode("utf-8")).hexdigest()]
            if self.schema_version >= 2:
                first = db.execute(
                    "SELECT hash FROM audit_events WHERE run_id = ? AND seq = 0", (run_id,)
                ).fetchone()
                parts.append("" if first is None else str(first[0]))
            if self.schema_version >= 3:
                extras = db.execute(
                    "SELECT recorded_at, elapsed_ms, truth_sha256 FROM run_extras WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                parts.append("" if extras is None else repr(tuple(extras)))
        return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()


class CorruptEventError(ValueError):
    """A stored audit row that can't be read as an event (a wrong type, an unknown actor, a bad
    timestamp or payload): someone wrote to the table without going through the store."""


def _event(run_id: str, row: tuple[object, ...]) -> AuditEvent:
    seq, ts, actor, action, payload_json, prev_hash, digest = row
    where = f"event {seq!r} of run {run_id}"
    if type(seq) is not int:
        raise CorruptEventError(f"{where}: sequence number is not an integer")
    texts = (ts, actor, action, payload_json, prev_hash, digest)
    if not all(isinstance(v, str) for v in texts):
        raise CorruptEventError(f"{where}: a text column holds something else")
    try:
        payload = json.loads(str(payload_json))
        if not isinstance(payload, dict):
            raise ValueError("payload is not a JSON object")
        timestamp = datetime.fromisoformat(str(ts))
        if timestamp.tzinfo is None:
            raise ValueError("timestamp has no time zone")
        return AuditEvent(
            seq=seq,
            ts=timestamp,
            run_id=run_id,
            actor=Actor(str(actor)),
            action=str(action),
            payload=payload,  # pyright: ignore[reportUnknownArgumentType]
            prev_hash=str(prev_hash),
            hash=str(digest),
        )
    except ValueError as exc:  # pydantic's ValidationError is a ValueError
        raise CorruptEventError(f"{where}: can't be read ({str(exc).splitlines()[0]})") from exc


def canonical_json(value: object) -> str:
    """The one JSON form used for hashing and storing audit payloads: sorted keys, no spaces,
    UTF-8 kept as is."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
