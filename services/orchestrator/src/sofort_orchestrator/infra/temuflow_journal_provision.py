"""Explicit Stage journal provisioning; not called by application startup."""
from __future__ import annotations

import argparse
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from .temuflow_frozen_submission import FROZEN_SUBMISSION_SCHEMA
from .temuflow_system_claim import SYSTEM_CLAIM_SCHEMA


JOURNAL = Path("/app/data/temuflow/record-only.sqlite3")
LOCK_NAME = ".record-only-worker.lock"
_FROZEN_FIELDS = (
    "seller", "namespace", "kid", "source_revision", "source_digest", "frozen_source",
    "request_body", "request_fingerprint", "submitted_by", "policy_source", "owner_policy_id",
)
_CLAIM_FIELDS = (
    "seller", "namespace", "kid", "ean", "source_revision", "source_digest", "policy_id",
    "policy_source", "request_fingerprint", "body_digest", "idempotency_key", "state", "command_id",
)
_FIELDS = _CLAIM_FIELDS + ("record_only_request_id", "record_only_status")


def _private(path: Path, *, directory: bool = False) -> None:
    metadata = path.lstat()
    if (
        metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077
        or (directory and not stat.S_ISDIR(metadata.st_mode))
        or (not directory and (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1))
    ):
        raise ValueError("Private Stage journal permissions are invalid")


def _fields(db, table: str) -> tuple[str, ...]:
    return tuple(row[1] for row in db.execute(f"PRAGMA table_info({table})"))


def _verify(db) -> None:
    if (_fields(db, "temuflow_frozen_submission") != _FROZEN_FIELDS
            or _fields(db, "temuflow_system_intake") != _FIELDS):
        raise ValueError("Stage journal schema is not the required version")
    # Compare complete uniqueness constraints, not merely column names.
    tables = {
        "temuflow_frozen_submission": {
            ("seller", "namespace", "kid", "source_revision"), ("seller", "namespace", "kid", "source_digest"),
        },
        "temuflow_system_intake": {
            ("seller", "kid"), ("seller", "ean"), ("idempotency_key",), ("command_id",),
            ("record_only_request_id",),
        },
    }
    for table, constraints in tables.items():
        unique = set()
        for _, name, is_unique, _, partial in db.execute(f"PRAGMA index_list({table})"):
            if is_unique and not partial:
                unique.add(tuple(row[2] for row in db.execute("SELECT * FROM pragma_index_info(?)", (name,))))
        if not constraints.issubset(unique):
            raise ValueError("Stage journal uniqueness is not the required version")


def _create_private(path: Path) -> None:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)


def main() -> None:
    parser = argparse.ArgumentParser(description="Explicit Stage-only record-only journal setup; keep worker stopped")
    parser.add_argument("action", choices=("init", "upgrade", "verify"))
    args = parser.parse_args()
    if os.getenv("APP_ENV") != "stage" or os.getenv("TEMUFLOW_RECORD_ONLY_WORKER_ENABLED", "0") != "0":
        raise SystemExit("Stage identity and a stopped worker are required")
    lock = JOURNAL.parent / LOCK_NAME
    if args.action == "init":
        JOURNAL.parent.mkdir(mode=0o700, exist_ok=True)
    _private(JOURNAL.parent, directory=True)
    if args.action == "init":
        _create_private(JOURNAL)
        _create_private(lock)
    _private(JOURNAL)
    if args.action != "upgrade":
        _private(lock)
    with closing(sqlite3.connect(JOURNAL.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        if args.action == "init":
            db.execute(FROZEN_SUBMISSION_SCHEMA)
            db.execute(SYSTEM_CLAIM_SCHEMA)
        elif args.action == "upgrade":
            if _fields(db, "temuflow_frozen_submission") != _FROZEN_FIELDS:
                raise ValueError("Unrecognized frozen submission schema; no change")
            fields = _fields(db, "temuflow_system_intake")
            if fields == _CLAIM_FIELDS:
                db.execute("ALTER TABLE temuflow_system_intake ADD COLUMN record_only_request_id TEXT")
                db.execute("CREATE UNIQUE INDEX temuflow_record_only_request_uq ON temuflow_system_intake(record_only_request_id)")
                fields += ("record_only_request_id",)
            if fields == _CLAIM_FIELDS + ("record_only_request_id",):
                db.execute("ALTER TABLE temuflow_system_intake ADD COLUMN record_only_status TEXT")
            if not lock.exists():
                _create_private(lock)
            _private(lock)
        _verify(db)
    print("Stage record-only journal schema checked")


if __name__ == "__main__":
    main()
