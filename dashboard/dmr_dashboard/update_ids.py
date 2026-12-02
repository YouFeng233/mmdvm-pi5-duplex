"""Download, validate, then atomically replace the public DMR identity table."""
from contextlib import closing
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import shutil
import tempfile
import time
import urllib.request

SOURCE = "https://radioid.net/static/user.csv"

def build_database(source, destination, min_rows=100000, previous_rows=0):
    count = 0
    db = sqlite3.connect(str(destination))
    try:
        db.execute("CREATE TABLE identities (id INTEGER PRIMARY KEY, callsign TEXT, name TEXT, city TEXT, state TEXT, country TEXT)")
        db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        with Path(source).open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            required = {"RADIO_ID", "CALLSIGN", "FIRST_NAME", "COUNTRY"}
            if not required.issubset(set(reader.fieldnames or [])):
                raise ValueError("RadioID CSV header does not match the expected schema")
            for row in reader:
                if not any(row.values()):
                    continue
                try:
                    radio_id = int(row["RADIO_ID"])
                except (ValueError, TypeError):
                    raise ValueError("invalid DMR ID in CSV") from None
                callsign = (row.get("CALLSIGN") or "").strip()
                if not 1 <= radio_id <= 16777215 or not callsign or len(callsign) > 32:
                    raise ValueError("invalid identity entry")
                clean = lambda key: (row.get(key) or "").strip()[:160]
                name = " ".join(filter(None, (clean("FIRST_NAME"), clean("LAST_NAME"))))
                db.execute("INSERT INTO identities VALUES (?,?,?,?,?,?)", (
                    radio_id, callsign, name, clean("CITY"), clean("STATE"), clean("COUNTRY")))
                count += 1
        if count < min_rows:
            raise ValueError("identity table is unexpectedly small")
        if previous_rows and count < previous_rows * 0.8:
            raise ValueError("identity table shrank by more than 20%; keeping the existing table")
        with Path(source).open("rb") as source_bytes:
            digest = hashlib.file_digest(source_bytes, "sha256").hexdigest()
        metadata = {"rows": count, "updated": time.time(), "source": SOURCE, "sha256": digest}
        db.executemany("INSERT INTO metadata VALUES (?,?)", [(k, json.dumps(v)) for k, v in metadata.items()])
        db.commit()
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("identity database integrity check failed")
        return metadata
    finally:
        db.close()

def metadata(directory):
    path = Path(directory) / "current" / "identities.sqlite"
    try:
        if not path.is_file():
            return {}
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return {key: json.loads(value) for key, value in db.execute("SELECT key,value FROM metadata")}
    except (OSError, sqlite3.Error, ValueError):
        return {}

def update(directory, force=False):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    old = metadata(directory)
    if not force and time.time() - old.get("updated", 0) < 3 * 86400:
        return {**old, "skipped": "not yet three days old"}
    # Both consumers follow one atomically replaced pointer, so CSV and SQLite
    # always belong to the same validated release, including after power loss.
    staging = Path(tempfile.mkdtemp(prefix="release-", dir=directory))
    csv_name, db_name = staging / "users.csv", staging / "identities.sqlite"
    pointer = directory / (".current-" + staging.name)
    published = False
    try:
        size, deadline = 0, time.monotonic() + 600
        with csv_name.open("wb") as output:
            request = urllib.request.Request(SOURCE, headers={"User-Agent": "DMR-Desk-ID-Updater/0.1"})
            with urllib.request.urlopen(request, timeout=30) as response:
                if response.status != 200:
                    raise ValueError("identity download failed")
                while True:
                    chunk = response.read(65536)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > 100 * 1024 * 1024 or time.monotonic() > deadline:
                        raise ValueError("identity download exceeded limits")
                    output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        result = build_database(csv_name, db_name, previous_rows=old.get("rows", 0))
        os.chmod(staging, 0o755)
        for path in (db_name, csv_name):
            os.chmod(path, 0o644)
            with path.open("rb") as data:
                os.fsync(data.fileno())
        os.symlink(staging.name, pointer, target_is_directory=True)
        os.replace(pointer, directory / "current")
        published = True
        # A failure after commit must not be reported as a failed update.
        try:
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            releases = sorted((p for p in directory.glob("release-*") if p.is_dir() and not p.is_symlink()),
                              key=lambda p: p.stat().st_mtime, reverse=True)
            for previous in releases[2:]:
                if previous != staging:
                    shutil.rmtree(previous)
        except OSError:
            pass
        return result
    finally:
        pointer.unlink(missing_ok=True)
        if not published:
            shutil.rmtree(staging)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("/var/lib/dmr-ids"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    import fcntl
    args.directory.mkdir(parents=True, exist_ok=True)
    with (args.directory / ".update.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(update(args.directory, args.force), ensure_ascii=False))

if __name__ == "__main__":
    main()
