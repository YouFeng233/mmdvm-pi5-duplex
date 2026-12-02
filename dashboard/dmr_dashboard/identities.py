"""Read public RadioID identity data without keeping a stale SQLite connection."""
from contextlib import closing
from pathlib import Path
import sqlite3

class IdentityLookup:
    def __init__(self, path):
        self.path = Path(path)
    def get(self, radio_id, default=None):
        try:
            if not self.path.is_file():
                return default
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
                row = db.execute("SELECT callsign,name,city,state,country FROM identities WHERE id=?", (int(radio_id),)).fetchone()
                return dict(zip(("callsign", "name", "city", "state", "country"), row)) if row else default
        except (sqlite3.Error, ValueError, OSError):
            return default
