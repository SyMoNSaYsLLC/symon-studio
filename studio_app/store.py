"""Small server-side store. One transaction per completed conversation turn."""
from contextlib import contextmanager
import json
import sqlite3
import time
import uuid

from runtime.config import HOME


class Store:
    def __init__(self, path=None):
        self.path = path or HOME / "data" / "studio.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,title TEXT,updated INTEGER);
                CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY,chat TEXT REFERENCES chats(id),
                    messages TEXT,events TEXT);
                CREATE TABLE IF NOT EXISTS connectors(id TEXT PRIMARY KEY,url TEXT UNIQUE,catalog TEXT,
                    enabled TEXT,status TEXT);
                CREATE TABLE IF NOT EXISTS credentials(connector TEXT,kind TEXT,payload BLOB,
                    PRIMARY KEY(connector,kind));
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def chats(self):
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM chats ORDER BY updated DESC")]

    def turns(self, chat, *, latest=None):
        with self.db() as db:
            query = "SELECT messages,events FROM turns WHERE chat=? ORDER BY id"
            if latest is None:
                rows = db.execute(query, (chat,))
            else:
                rows = reversed(db.execute(query + " DESC LIMIT ?", (chat, latest)).fetchall())
            return [(json.loads(row[0]), json.loads(row[1])) for row in rows]

    def save(self, chat, prompt, messages, events):
        now = time.time_ns()
        with self.db() as db:
            db.execute("INSERT INTO chats VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated",
                       (chat, prompt[:72], now))
            db.execute("INSERT INTO turns(chat,messages,events) VALUES(?,?,?)",
                       (chat, json.dumps(messages), json.dumps(events)))

    def connectors(self):
        with self.db() as db:
            rows = db.execute("SELECT * FROM connectors ORDER BY rowid")
            return [dict(r) | {"catalog": json.loads(r["catalog"]), "enabled": json.loads(r["enabled"])}
                    for r in rows]

    def add(self, url):
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO connectors VALUES(?,?,'[]','[]','Discovering')",
                       (uuid.uuid4().hex, url))
            return db.execute("SELECT id FROM connectors WHERE url=?", (url,)).fetchone()[0]

    def get(self, cid):
        return next((c for c in self.connectors() if c["id"] == cid), None)

    def status(self, cid, message):
        with self.db() as db:
            db.execute("UPDATE connectors SET status=? WHERE id=?", (message, cid))

    def discovered(self, cid, catalog):
        names = {t["name"] for t in catalog}
        with self.db() as db:
            old = json.loads(db.execute("SELECT enabled FROM connectors WHERE id=?", (cid,)).fetchone()[0])
            db.execute("UPDATE connectors SET catalog=?,enabled=?,status='Connected' WHERE id=?",
                       (json.dumps(catalog), json.dumps([n for n in old if n in names]), cid))

    def enable(self, cid, names):
        with self.db() as db:
            row = db.execute("SELECT catalog FROM connectors WHERE id=?", (cid,)).fetchone()
            if not row or not set(names) <= {t["name"] for t in json.loads(row[0])}:
                raise ValueError("Select discovered tools only.")
            db.execute("UPDATE connectors SET enabled=? WHERE id=?", (json.dumps(sorted(set(names))), cid))
