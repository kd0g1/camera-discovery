import sqlite3, uuid, json
from pathlib import Path
from datetime import datetime, timezone

def now():
    return datetime.now(timezone.utc).isoformat()

class Database:
    def __init__(self, path):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS cameras (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, source_name TEXT NOT NULL,
              source_url TEXT NOT NULL, stream_url TEXT, category TEXT, country TEXT,
              location TEXT, latitude REAL, longitude REAL, description TEXT,
              stream_format TEXT, hostname TEXT, public_ip TEXT,
              status TEXT DEFAULT 'unknown', last_checked TEXT,
              discovered_at TEXT NOT NULL, updated_at TEXT NOT NULL, extra_json TEXT,
              UNIQUE(source_name, source_url))""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_country ON cameras(country)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_category ON cameras(category)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_status ON cameras(status)")

    def conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def upsert(self, x):
        stamp = now()
        with self.conn() as c:
            old = c.execute("SELECT id,discovered_at FROM cameras WHERE source_name=? AND source_url=?",
                            (x["source_name"], x["source_url"])).fetchone()
            cid = old["id"] if old else str(uuid.uuid4())
            first = old["discovered_at"] if old else stamp
            c.execute("""INSERT INTO cameras VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT(source_name,source_url) DO UPDATE SET
              name=excluded.name,stream_url=excluded.stream_url,category=excluded.category,
              country=excluded.country,location=excluded.location,latitude=excluded.latitude,
              longitude=excluded.longitude,description=excluded.description,
              stream_format=excluded.stream_format,hostname=excluded.hostname,
              public_ip=excluded.public_ip,updated_at=excluded.updated_at,extra_json=excluded.extra_json""",
              (cid,x["name"],x["source_name"],x["source_url"],x.get("stream_url"),x.get("category"),
               x.get("country"),x.get("location"),x.get("latitude"),x.get("longitude"),
               x.get("description"),x.get("stream_format"),x.get("hostname"),x.get("public_ip"),
               "unknown",None,first,stamp,json.dumps(x.get("extra",{}))))
        return cid

    def list_cameras(self, country=None, category=None, status=None, limit=100, offset=0):
        filters, vals = [], []
        for col, val in (("country",country),("category",category),("status",status)):
            if val: filters.append(col+"=?"); vals.append(val)
        where = (" WHERE "+" AND ".join(filters)) if filters else ""
        vals += [limit,offset]
        with self.conn() as c:
            rows = c.execute("SELECT * FROM cameras"+where+" ORDER BY discovered_at DESC LIMIT ? OFFSET ?", vals).fetchall()
        return [self.row(r) for r in rows]

    def get_camera(self, cid):
        with self.conn() as c: r = c.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchone()
        return self.row(r) if r else None

    def all_for_check(self):
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT id,source_name,source_url FROM cameras")]

    def set_status(self, cid, status):
        with self.conn() as c:
            c.execute("UPDATE cameras SET status=?,last_checked=?,updated_at=? WHERE id=?",
                      (status,now(),now(),cid))

    def stats(self):
        with self.conn() as c:
            total=c.execute("SELECT COUNT(*) FROM cameras").fetchone()[0]
            online=c.execute("SELECT COUNT(*) FROM cameras WHERE status='online'").fetchone()[0]
            sources=c.execute("SELECT COUNT(DISTINCT source_name) FROM cameras").fetchone()[0]
        return {"total_cameras":total,"online":online,"sources":sources}

    @staticmethod
    def row(r):
        d=dict(r); d["extra"]=json.loads(d.pop("extra_json") or "{}"); return d
