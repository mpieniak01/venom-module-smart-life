from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE home_scenes (
    position INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    revision INTEGER NOT NULL DEFAULT 1,
    definition TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
)
"""

_CREATE = """
INSERT INTO home_scenes (position, id, definition)
VALUES ((SELECT COALESCE(MAX(position), 0) + 1 FROM home_scenes), ?, ?)
ON CONFLICT(id) DO UPDATE SET
    position = excluded.position,
    revision = home_scenes.revision + 1,
    definition = excluded.definition,
    deleted = 0
WHERE home_scenes.deleted = 1
RETURNING id, revision, definition
"""


class SceneNotFound(LookupError):
    """The scene does not exist in the active library."""


class SceneConflict(ValueError):
    """The identifier exists or the supplied revision is stale."""


@dataclass(frozen=True, slots=True)
class StoredScene:
    id: str
    revision: int
    definition: dict[str, Any]


def _decode(row: tuple[str, int, str]) -> StoredScene:
    scene_id, revision, definition = row
    return StoredScene(scene_id, revision, json.loads(definition))


def _initialized(conn: sqlite3.Connection) -> bool:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, _SCHEMA_VERSION):
        raise ValueError(f"Unsupported Smart Home database version: {version}")
    return version == _SCHEMA_VERSION


class SceneStore:
    """Persist scene definitions and their revisions in display order."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _open(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        mode = "rw" if write else "ro"
        uri = f"{self.path.resolve().as_uri()}?mode={mode}"
        with closing(sqlite3.connect(uri, uri=True, timeout=15)) as conn, conn:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn

    def initialize(
        self, legacy_scenes: dict[str, dict[str, Any]],
        *, allow_write: Callable[[], None] | None = None,
    ) -> None:
        """Create and seed the library atomically, including an empty import."""
        if self.path.is_file():
            with self._open() as conn:
                if _initialized(conn):
                    return

        if allow_write is not None:
            allow_write()
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)

        with self._open(write=True) as conn:
            if _initialized(conn):
                return
            conn.execute(_SCHEMA)
            conn.executemany(
                "INSERT INTO home_scenes (id, definition) VALUES (?, ?)",
                (
                    (scene_id, json.dumps(definition, allow_nan=False))
                    for scene_id, definition in legacy_scenes.items()
                ),
            )
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")

    def list(self) -> list[StoredScene]:
        with self._open() as conn:
            rows = conn.execute(
                "SELECT id, revision, definition FROM home_scenes "
                "WHERE deleted = 0 ORDER BY position"
            ).fetchall()
        return [_decode(row) for row in rows]

    def get(self, scene_id: str) -> StoredScene | None:
        with self._open() as conn:
            row = conn.execute(
                "SELECT id, revision, definition FROM home_scenes WHERE id = ? AND deleted = 0",
                (scene_id,),
            ).fetchone()
        return _decode(row) if row is not None else None

    def create(self, scene_id: str, definition: dict[str, Any]) -> StoredScene:
        payload = json.dumps(definition, allow_nan=False)
        with self._open(write=True) as conn:
            row = conn.execute(_CREATE, (scene_id, payload)).fetchone()
            if row is None:
                raise SceneConflict(scene_id)
        return _decode(row)

    @staticmethod
    def _raise_revision_error(conn: sqlite3.Connection, scene_id: str) -> None:
        exists = conn.execute(
            "SELECT 1 FROM home_scenes WHERE id = ? AND deleted = 0", (scene_id,)
        ).fetchone()
        if exists is None:
            raise SceneNotFound(scene_id)
        raise SceneConflict(scene_id)

    def update(self, scene_id: str, revision: int, definition: dict[str, Any]) -> StoredScene:
        payload = json.dumps(definition, allow_nan=False)
        with self._open(write=True) as conn:
            row = conn.execute(
                "UPDATE home_scenes SET definition = ?, revision = revision + 1 "
                "WHERE id = ? AND revision = ? AND deleted = 0 "
                "RETURNING id, revision, definition",
                (payload, scene_id, revision),
            ).fetchone()
            if row is None:
                self._raise_revision_error(conn, scene_id)
        return _decode(row)

    def delete(self, scene_id: str, revision: int) -> None:
        with self._open(write=True) as conn:
            result = conn.execute(
                "UPDATE home_scenes SET deleted = 1, definition = '{}', revision = revision + 1 "
                "WHERE id = ? AND revision = ? AND deleted = 0",
                (scene_id, revision),
            )
            if result.rowcount == 0:
                self._raise_revision_error(conn, scene_id)
