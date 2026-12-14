"""SQLite definitions, execution history and runner ownership for Smart Life."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NoReturn

from .automation_models import ACTIVE_STATUSES, RunRecord

_RETENTION = timedelta(days=30)

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS automation_rules (
        position INTEGER PRIMARY KEY,
        id TEXT NOT NULL UNIQUE,
        revision INTEGER NOT NULL DEFAULT 1,
        definition TEXT NOT NULL,
        deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS automation_runs (
        id TEXT PRIMARY KEY NOT NULL,
        rule_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        trigger_key TEXT NOT NULL,
        device_id TEXT,
        started_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        active INTEGER NOT NULL CHECK (active IN (0, 1)),
        record TEXT NOT NULL,
        UNIQUE (rule_id, trigger_key)
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS automation_runs_active_by_rule
    ON automation_runs (rule_id) WHERE active = 1
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS automation_runs_active_by_device
    ON automation_runs (device_id) WHERE active = 1 AND device_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS automation_runs_by_start
    ON automation_runs (started_at DESC, id DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS automation_runs_by_rule_and_start
    ON automation_runs (rule_id, started_at DESC, id DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS automation_runs_completed_by_update
    ON automation_runs (updated_at) WHERE active = 0
    """,
)

_CREATE_RULE = """
INSERT INTO automation_rules (position, id, definition)
VALUES ((SELECT COALESCE(MAX(position), 0) + 1 FROM automation_rules), ?, ?)
ON CONFLICT(id) DO UPDATE SET
    position = excluded.position,
    revision = automation_rules.revision + 1,
    definition = excluded.definition,
    deleted = 0
WHERE automation_rules.deleted = 1
RETURNING id, revision, definition
"""


class RuleNotFound(LookupError):
    """The rule does not exist in the active library."""


class RuleConflict(ValueError):
    """The identifier exists or the supplied revision is stale."""


class RunConflict(ValueError):
    """The execution no longer belongs to the supplied reservation."""


@dataclass(frozen=True, slots=True)
class StoredRule:
    id: str
    revision: int
    definition: dict[str, Any]


def _decode_rule(row: tuple[str, int, str]) -> StoredRule:
    rule_id, revision, definition = row
    return StoredRule(rule_id, revision, json.loads(definition))


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def automation_leader(
    path: Path, *, suffix: str = ".runner.sqlite3",
) -> Iterator[bool]:
    """Attempt to acquire an exclusive SQLite lock in an independent file."""
    lock_path = path.resolve().with_suffix(suffix)
    lock_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with closing(sqlite3.connect(lock_path, timeout=0)) as conn:
        try:
            conn.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            error_code = exc.sqlite_errorcode & 0xFF
            if error_code not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                raise
            yield False
            return
        try:
            yield True
        finally:
            conn.rollback()


class AutomationStore:
    """Store editable rules and reserve each trigger before a device write."""

    def __init__(self, path: Path, *, on_run_change: Callable[[], None] | None = None) -> None:
        self.path = path
        self._on_run_change = on_run_change

    @contextmanager
    def _open(
        self, *, write: bool = False, create: bool = False,
    ) -> Iterator[sqlite3.Connection]:
        mode = "rwc" if create else "rw" if write else "ro"
        uri = f"{self.path.resolve().as_uri()}?mode={mode}"
        with closing(sqlite3.connect(uri, uri=True, timeout=15)) as conn, conn:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn

    def initialize(self) -> None:
        """Add automation tables without changing the scene schema version."""
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self._open(write=True, create=True) as conn:
            for statement in _SCHEMA:
                conn.execute(statement)

    def has_schema(self) -> bool:
        if not self.path.is_file():
            return False
        with self._open() as conn:
            return conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'automation_rules'"
            ).fetchone() is not None

    def list(self) -> list[StoredRule]:
        with self._open() as conn:
            rows = conn.execute(
                "SELECT id, revision, definition FROM automation_rules "
                "WHERE deleted = 0 ORDER BY position"
            ).fetchall()
        return [_decode_rule(row) for row in rows]

    def get(self, rule_id: str) -> StoredRule | None:
        with self._open() as conn:
            row = conn.execute(
                "SELECT id, revision, definition FROM automation_rules "
                "WHERE id = ? AND deleted = 0",
                (rule_id,),
            ).fetchone()
        return _decode_rule(row) if row is not None else None

    def create(self, rule_id: str, definition: dict[str, Any]) -> StoredRule:
        payload = json.dumps(definition, allow_nan=False)
        with self._open(write=True) as conn:
            row = conn.execute(_CREATE_RULE, (rule_id, payload)).fetchone()
            if row is None:
                raise RuleConflict(rule_id)
        return _decode_rule(row)

    @staticmethod
    def _raise_revision_error(conn: sqlite3.Connection, rule_id: str) -> NoReturn:
        exists = conn.execute(
            "SELECT 1 FROM automation_rules WHERE id = ? AND deleted = 0", (rule_id,)
        ).fetchone()
        if exists is None:
            raise RuleNotFound(rule_id)
        raise RuleConflict(rule_id)

    def update(self, rule_id: str, revision: int, definition: dict[str, Any]) -> StoredRule:
        payload = json.dumps(definition, allow_nan=False)
        with self._open(write=True) as conn:
            row = conn.execute(
                "UPDATE automation_rules SET definition = ?, revision = revision + 1 "
                "WHERE id = ? AND revision = ? AND deleted = 0 "
                "RETURNING id, revision, definition",
                (payload, rule_id, revision),
            ).fetchone()
            if row is None:
                self._raise_revision_error(conn, rule_id)
        return _decode_rule(row)

    def delete(self, rule_id: str, revision: int) -> None:
        with self._open(write=True) as conn:
            result = conn.execute(
                "UPDATE automation_rules "
                "SET deleted = 1, definition = '{}', revision = revision + 1 "
                "WHERE id = ? AND revision = ? AND deleted = 0",
                (rule_id, revision),
            )
            if result.rowcount == 0:
                self._raise_revision_error(conn, rule_id)

    async def reserve(self, run: RunRecord) -> bool:
        reserved = await asyncio.to_thread(self._reserve, run)
        if reserved and self._on_run_change is not None:
            self._on_run_change()
        return reserved

    def _reserve(self, run: RunRecord) -> bool:
        if run.status != "pending":
            raise RunConflict(run.id)
        with self._open(write=True) as conn:
            result = conn.execute(
                """
                INSERT INTO automation_runs (
                    id, rule_id, revision, trigger_key, device_id,
                    started_at, updated_at, active, record
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT DO NOTHING
                """,
                (
                    run.id, run.rule_id, run.revision, run.trigger_key, run.device_id,
                    _utc_iso(run.started_at), _utc_iso(run.updated_at), run.model_dump_json(),
                ),
            )
            return result.rowcount == 1

    async def save(self, run: RunRecord) -> None:
        await asyncio.to_thread(self._save, run)
        if self._on_run_change is not None:
            self._on_run_change()

    def _save(self, run: RunRecord) -> None:
        active = run.status in ACTIVE_STATUSES
        payload = run.model_dump_json()
        updated_at = _utc_iso(run.updated_at)
        with self._open(write=True) as conn:
            result = conn.execute(
                """
                UPDATE automation_runs SET updated_at = ?, active = ?, record = ?
                WHERE id = ? AND rule_id = ? AND revision = ? AND trigger_key = ?
                  AND device_id IS ? AND started_at = ? AND updated_at <= ? AND active = 1
                """,
                (
                    updated_at, int(active), payload,
                    run.id, run.rule_id, run.revision, run.trigger_key,
                    run.device_id, _utc_iso(run.started_at), updated_at,
                ),
            )
            if result.rowcount == 0:
                current = conn.execute(
                    "SELECT record FROM automation_runs WHERE id = ?", (run.id,)
                ).fetchone()
                if current is None or current[0] != payload:
                    raise RunConflict(run.id)
            if not active:
                conn.execute(
                    "DELETE FROM automation_runs WHERE active = 0 AND updated_at < ?",
                    (_utc_iso(run.updated_at - _RETENTION),),
                )

    async def active_runs(self) -> list[RunRecord]:
        return await asyncio.to_thread(self._active_runs)

    def _active_runs(self) -> list[RunRecord]:
        with self._open() as conn:
            rows = conn.execute(
                "SELECT record FROM automation_runs WHERE active = 1 ORDER BY started_at, id"
            ).fetchall()
        return [RunRecord.model_validate_json(payload) for (payload,) in rows]

    def current_runs(self) -> list[RunRecord]:
        """Prefer an in-flight execution, otherwise show the current revision's latest run."""
        with self._open() as conn:
            rows = conn.execute(
                """
                SELECT run.record
                FROM automation_rules AS rule
                JOIN automation_runs AS run ON run.id = (
                    SELECT candidate.id
                    FROM automation_runs AS candidate
                    WHERE candidate.rule_id = rule.id
                      AND (candidate.active = 1 OR candidate.revision = rule.revision)
                    ORDER BY candidate.active DESC, candidate.started_at DESC, candidate.id DESC
                    LIMIT 1
                )
                WHERE rule.deleted = 0
                ORDER BY rule.position
                """
            ).fetchall()
        return [RunRecord.model_validate_json(payload) for (payload,) in rows]

    def list_runs(self, limit: int = 50, *, rule_id: str | None = None) -> list[RunRecord]:
        if not 1 <= limit <= 200:
            raise ValueError("Execution history limit must be between 1 and 200")
        with self._open() as conn:
            if rule_id is None:
                rows = conn.execute(
                    "SELECT record FROM automation_runs ORDER BY started_at DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT record FROM automation_runs WHERE rule_id = ? "
                    "ORDER BY started_at DESC, id DESC LIMIT ?",
                    (rule_id, limit),
                ).fetchall()
        return [RunRecord.model_validate_json(payload) for (payload,) in rows]
