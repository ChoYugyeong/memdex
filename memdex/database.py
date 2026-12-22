"""SQLite connection boundaries, short write transactions and offline snapshots."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid


def wal_reset_fixed(version=None):
    """Official fix and backports: sqlite.org/wal.html#walresetbug (2026)."""
    version = tuple(version or sqlite3.sqlite_version_info)
    return (version >= (3, 51, 3) or (3, 50, 7) <= version < (3, 51, 0)
            or (3, 44, 6) <= version < (3, 45, 0))


@contextmanager
def read_connection(path, timeout=2):
    """One short, coherent, read-only transaction; never initialize or migrate."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError("refusing to open a symlinked Memdex database path")
    if not path.exists():
        yield None
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=timeout)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


@contextmanager
def write_transaction(db):
    """Lock before checking mutable state; a nested call cannot commit its caller."""
    nested = db.in_transaction
    savepoint = "memdex_" + uuid.uuid4().hex
    db.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
    try:
        yield db
        if nested:
            db.execute(f"RELEASE {savepoint}")
        else:
            db.commit()
    except BaseException:
        if nested:
            db.execute(f"ROLLBACK TO {savepoint}")
            db.execute(f"RELEASE {savepoint}")
        else:
            db.rollback()
        raise


# Snapshots memdex takes by itself carry this prefix. Retention only ever deletes files with it: a
# snapshot a person asked for (`memdex backup`, the one before `relocate --apply`) is never removed.
AUTO_PREFIX = "memdex-auto-"


def auto_backup_settings():
    """(days between automatic snapshots, how many to keep) from MEMDEX_AUTO_BACKUP / MEMDEX_BACKUP_KEEP.

    0 days turns automatic snapshots off. Defaults: one a day, the newest three kept.
    """
    def number(name, default, cast):
        try:
            return max(cast(0), cast(os.environ.get(name, "").strip() or default))
        except ValueError:
            return cast(default)
    return number("MEMDEX_AUTO_BACKUP", "1", float), max(1, number("MEMDEX_BACKUP_KEEP", "3", int))


def backup_due(source, directory=None, every_days=1.0, now=None):
    """Whether an automatic snapshot should be taken now. Reads only; never initializes the database.

    Due when the newest snapshot of any kind is older than `every_days`. A database with no snapshot is
    due once its first session is that old: a database made a minute ago (a test, a fresh install) holds
    nothing yet that a snapshot would save.
    """
    if not every_days or every_days <= 0 or str(source) == ":memory:":
        return False
    source = Path(source).absolute()
    directory = Path(directory) if directory else source.parent / "backups"
    now = now or time.time()
    span = every_days * 86400
    try:
        newest = max((p.stat().st_mtime for p in directory.glob("memdex-*.db")), default=0)
        if newest:
            return now - newest >= span
        with read_connection(source) as db:
            if db is None:
                return False
            first = db.execute("SELECT min(started_at) FROM sessions").fetchone()[0]
        return bool(first) and now - first >= span
    except (sqlite3.Error, OSError, ValueError):
        return False


def prune_auto_backups(directory, keep=3, now=None):
    """Delete automatic snapshots beyond the newest `keep`, and automatic .partial files a day old (a
    snapshot whose process was killed). Returns the paths removed. Files without AUTO_PREFIX are not touched."""
    directory = Path(directory)
    now = now or time.time()
    removed = []
    autos = sorted(directory.glob(AUTO_PREFIX + "*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    doomed = [(p, p.with_suffix(".json")) for p in autos[max(1, int(keep)):]]
    doomed += [(p,) for p in directory.glob(AUTO_PREFIX + "*.partial") if now - p.stat().st_mtime > 86400]
    for group in doomed:
        for path in group:
            try:
                path.unlink()
                removed.append(str(path))
            except OSError:
                pass
    return removed


def auto_backup(source, directory=None, every_days=None, keep=None, now=None):
    """Take the periodic snapshot when one is due, then trim the automatic ones. None when nothing was due.

    Two sessions that start in the same second may both find it due; each publishes its own verified
    snapshot and the trim keeps the newest, so the race costs one extra copy for a moment.
    """
    days, kept = auto_backup_settings()
    every_days = days if every_days is None else every_days
    keep = kept if keep is None else keep
    if not backup_due(source, directory, every_days, now):
        return None
    result = backup_database(source, directory, prefix=AUTO_PREFIX)
    result["removed"] = prune_auto_backups(Path(result["path"]).parent, keep, now)
    return result


def backup_database(source, directory=None, *, timeout=120, prefix="memdex-"):
    """Publish a verified standalone snapshot. The source is opened read-only.

    Do not copy a live .db without its WAL. Leave failed .partial files for
    diagnosis; only a fully checked and synced copy gets a .db extension.
    No automatic restore, or routing live reads to stale data. Nothing here deletes a snapshot;
    `prune_auto_backups` trims only the automatic ones.
    """
    source = Path(source).absolute()
    directory = Path(directory) if directory else source.parent / "backups"
    started = time.monotonic()
    with read_connection(source) as src:
        if src is None:
            raise ValueError("Database does not exist; no backup was created.")
        version = src.execute("PRAGMA user_version").fetchone()[0]
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / (prefix + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                              + "-" + uuid.uuid4().hex[:12] + ".db")
        partial = target.with_suffix(".partial")
        fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)

        def progress(status, remaining, total):
            if time.monotonic() - started > timeout:
                raise TimeoutError("Backup exceeded its time limit; partial file was not published.")

        with closing(sqlite3.connect(str(partial), timeout=2)) as dest:
            dest.execute("PRAGMA synchronous=FULL")
            src.backup(dest, pages=256, progress=progress, sleep=0.05)
            dest.execute("PRAGMA journal_mode=DELETE")
            integrity = [row[0] for row in dest.execute("PRAGMA integrity_check")]
            if integrity != ["ok"]:
                raise ValueError("Backup integrity check failed; partial file was not published.")
    digest = hashlib.sha256()
    # Windows _commit requires a writable handle even though hashing only reads.
    with partial.open("r+b") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        os.fsync(stream.fileno())
    # Unique paths are reserved by this invocation; rename never reuses an older backup.
    if target.exists():
        raise FileExistsError(target)
    partial.rename(target)
    result = dict(path=str(target), source=str(source), bytes=target.stat().st_size,
                  schema=version, sha256=digest.hexdigest(), integrity="ok",
                  created_at=datetime.now(timezone.utc).isoformat(), sqlite=sqlite3.sqlite_version)
    with target.with_suffix(".json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    return result
