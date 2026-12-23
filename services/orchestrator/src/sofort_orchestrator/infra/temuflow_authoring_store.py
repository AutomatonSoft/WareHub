"""Private append-only editable drafts; separate from every submission journal."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

STORE = Path("/app/data/temuflow-authoring/drafts.sqlite3")
MAX_BYTES = 256 * 1024
SCHEMA = """CREATE TABLE temu_authoring_draft (
    actor_id TEXT NOT NULL, kid_id INTEGER NOT NULL, source_ean TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0), payload TEXT NOT NULL,
    PRIMARY KEY(actor_id, kid_id, source_ean, revision)
)"""
_COLUMNS = ("actor_id", "kid_id", "source_ean", "revision", "payload")


class DraftConflict(ValueError):
    pass


def _private(path: Path, *, directory: bool = False):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077 or (not directory and info.st_nlink != 1)):
        raise ValueError("Private draft storage unavailable")


def _verify(db):
    info = list(db.execute("PRAGMA table_info(temu_authoring_draft)"))
    if (tuple(row[1] for row in info) != _COLUMNS
            or tuple(row[5] for row in info) != (1, 2, 3, 4, 0)
            or db.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]):
        raise ValueError("Private draft schema unavailable")


def provision(path: Path):
    """Run explicitly, not at API or service startup. Never replace an existing file."""
    _private(path.parent, directory=True)
    if path.parent.resolve() != path.parent:
        raise ValueError("Private draft path unavailable")
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)) as db:
        db.execute(SCHEMA)
        _verify(db)
        db.commit()


def _open(path: Path, *, read_only: bool):
    _private(path.parent, directory=True)
    _private(path)
    if path.parent.resolve() != path.parent:
        raise ValueError("Private draft path unavailable")
    db = sqlite3.connect(path.resolve().as_uri() + ("?mode=ro" if read_only else "?mode=rw"),
                         uri=True, timeout=3)
    try:
        _verify(db)
        if not read_only:
            db.execute("PRAGMA synchronous=FULL")
        return db
    except (ValueError, sqlite3.Error):
        db.close()
        raise


def verify_provisioned(path: Path):
    """Metadata/schema only, no draft rows or writes."""
    if stat.S_IMODE(path.parent.lstat().st_mode) != 0o700 or stat.S_IMODE(path.lstat().st_mode) != 0o600:
        raise ValueError("Private draft storage unavailable")
    with closing(_open(path, read_only=True)):
        pass


def _latest(db, identity):
    row = db.execute("SELECT revision,payload FROM temu_authoring_draft WHERE actor_id=? "
                     "AND kid_id=? AND source_ean=? ORDER BY revision DESC LIMIT 1", identity).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, None)


def load(path: Path, identity):
    with closing(_open(path, read_only=True)) as db:
        return _latest(db, identity)


def save(path: Path, identity, expected_revision: int, payload: dict):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(body.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Draft too large")
    with closing(_open(path, read_only=False)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            revision, _ = _latest(db, identity)
            if revision != expected_revision or revision >= 10_000:
                raise DraftConflict
            db.execute("INSERT INTO temu_authoring_draft VALUES(?,?,?,?,?)", (*identity, revision + 1, body))
            db.commit()
            return revision + 1
        except (DraftConflict, sqlite3.Error, ValueError):
            db.rollback()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Explicitly provision private Stage authoring drafts (no overwrite).")
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--provision", action="store_true")
    operation.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if os.getenv("APP_ENV") != "stage":
        raise SystemExit("Stage only")
    if args.provision:
        provision(STORE)
    else:
        verify_provisioned(STORE)
