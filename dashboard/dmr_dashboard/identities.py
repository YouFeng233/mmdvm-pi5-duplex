"""Read public RadioID identity data without keeping a stale SQLite connection."""
from contextlib import closing
from pathlib import Path
import sqlite3
from itertools import islice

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

    def get_many(self, radio_ids):
        """Bounded one-connection lookup for a recording page, always read-only."""
        values=list(islice(iter(radio_ids),101))
        if len(values)>100:return {}
        ids=sorted({value for value in values if type(value) is int and 0<value<2**24})
        if not ids:return {}
        try:
            if not self.path.is_file():return {}
            with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.2)) as db:
                rows=db.execute("SELECT id,callsign,name,city,state,country FROM identities WHERE id IN ("+
                                ",".join("?" for _ in ids)+")",ids).fetchall()
                return {row[0]:dict(zip(("callsign","name","city","state","country"),row[1:])) for row in rows}
        except (sqlite3.Error,ValueError,OSError):
            return {}
