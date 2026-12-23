import sqlite3, uuid, json, math
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

EARTH_RADIUS_MILES = 3958.7613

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
            # Added in v1.3; existing databases are upgraded in place.
            have = {r["name"] for r in c.execute("PRAGMA table_info(cameras)")}
            for col in ("last_seen", "view_url"):
                if col not in have:
                    c.execute(f"ALTER TABLE cameras ADD COLUMN {col} TEXT")
            c.execute("CREATE INDEX IF NOT EXISTS idx_country ON cameras(country)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_category ON cameras(category)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_status ON cameras(status)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_coordinates ON cameras(latitude, longitude)")

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path, timeout=30)
        try:
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            with c:
                yield c
        finally:
            c.close()

    def upsert_many(self, items):
        """Insert or refresh records in one transaction. IDs and discovery dates are kept."""
        stamp = now()
        cols = ("id,name,source_name,source_url,stream_url,category,country,location,latitude,longitude,"
                "description,stream_format,hostname,public_ip,status,last_checked,discovered_at,updated_at,"
                "extra_json,last_seen,view_url")
        # Sources that report no status leave the availability checker's result alone.
        sql = f"""INSERT INTO cameras ({cols}) VALUES ({",".join("?" * 21)})
              ON CONFLICT(source_name,source_url) DO UPDATE SET
              name=excluded.name,stream_url=excluded.stream_url,category=excluded.category,
              country=excluded.country,location=excluded.location,latitude=excluded.latitude,
              longitude=excluded.longitude,description=excluded.description,
              stream_format=excluded.stream_format,hostname=excluded.hostname,
              public_ip=excluded.public_ip,updated_at=excluded.updated_at,extra_json=excluded.extra_json,
              last_seen=excluded.last_seen,view_url=excluded.view_url,
              status=CASE WHEN excluded.last_checked IS NOT NULL THEN excluded.status
                          WHEN cameras.status='removed' THEN 'unknown' ELSE cameras.status END,
              last_checked=COALESCE(excluded.last_checked,cameras.last_checked)"""
        with self.conn() as c:
            c.executemany(sql, [
                (str(uuid.uuid4()),x["name"],x["source_name"],x["source_url"],x.get("stream_url"),x.get("category"),
                 x.get("country"),x.get("location"),x.get("latitude"),x.get("longitude"),
                 x.get("description"),x.get("stream_format"),x.get("hostname"),x.get("public_ip"),
                 x.get("status") or "unknown",stamp if x.get("status") else None,stamp,stamp,
                 json.dumps(x.get("extra",{})),stamp,x.get("view_url")) for x in items])

    def upsert(self, x):
        self.upsert_many([x])
        with self.conn() as c:
            return c.execute("SELECT id FROM cameras WHERE source_name=? AND source_url=?",
                             (x["source_name"], x["source_url"])).fetchone()["id"]

    def mark_missing(self, source, url_prefix, since):
        """Flag cameras a complete listing no longer contains. They return if relisted."""
        with self.conn() as c:
            c.execute("""UPDATE cameras SET status='removed',updated_at=? WHERE source_name=?
              AND substr(source_url,1,?)=? AND status IS NOT 'removed'
              AND (last_seen IS NULL OR last_seen<?)""",
              (now(), source, len(url_prefix), url_prefix, since))

    @staticmethod
    def _filters(country=None, category=None, status=None, source=None):
        filters, vals = [], []
        for col, val in (("country",country),("category",category),("status",status),("source_name",source)):
            if val:
                filters.append(col+"=?")
                vals.append(val)
        if not status:
            filters.append("status IS NOT 'removed'")
        return filters, vals

    def list_cameras(self, country=None, category=None, status=None, limit=100, offset=0, source=None):
        filters, vals = self._filters(country, category, status, source)
        with self.conn() as c:
            rows = c.execute("SELECT * FROM cameras WHERE "+" AND ".join(filters)+
                             " ORDER BY discovered_at DESC, id LIMIT ? OFFSET ?", vals+[limit,offset]).fetchall()
        return [self.row(r) for r in rows]

    def map_points(self, country=None, category=None, status=None, source=None):
        filters, vals = self._filters(country, category, status, source)
        filters += ["latitude BETWEEN -90 AND 90", "longitude BETWEEN -180 AND 180"]
        with self.conn() as c:
            return c.execute("SELECT id,name,source_name,status,category,country,location,latitude,longitude "
                             "FROM cameras WHERE "+" AND ".join(filters), vals).fetchall()

    def source_counts(self):
        with self.conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT source_name AS name, COUNT(*) AS cameras, MAX(last_seen) AS last_seen FROM cameras "
                "WHERE status IS NOT 'removed' GROUP BY source_name ORDER BY source_name")]

    def nearby_cameras(self, latitude, longitude, radius_miles, country=None,
                       category=None, status=None, source=None, limit=100):
        # First narrow candidates with a geographic bounding box.
        angular = radius_miles / EARTH_RADIUS_MILES
        lat_delta = math.degrees(angular)
        min_lat = max(-90.0, latitude - lat_delta)
        max_lat = min(90.0, latitude + lat_delta)
        filters = ["latitude IS NOT NULL", "longitude IS NOT NULL",
                   "latitude BETWEEN ? AND ?", "latitude >= -90 AND latitude <= 90",
                   "longitude >= -180 AND longitude <= 180"]
        vals = [min_lat, max_lat]

        # At/near a pole, use latitude bounds only; otherwise bound longitude too.
        if min_lat > -90.0 and max_lat < 90.0 and angular < math.pi:
            ratio = min(1.0, math.sin(angular) / max(1e-15, math.cos(math.radians(latitude))))
            lon_delta = math.degrees(math.asin(ratio))
            west, east = longitude - lon_delta, longitude + lon_delta
            if west < -180.0:
                filters.append("(longitude >= ? OR longitude <= ?)")
                vals.extend([west + 360.0, east])
            elif east > 180.0:
                filters.append("(longitude >= ? OR longitude <= ?)")
                vals.extend([west, east - 360.0])
            else:
                filters.append("longitude BETWEEN ? AND ?")
                vals.extend([west, east])

        extra_filters, extra_vals = self._filters(country, category, status, source)
        filters += extra_filters
        vals += extra_vals

        with self.conn() as c:
            rows = c.execute("SELECT * FROM cameras WHERE " + " AND ".join(filters), vals).fetchall()

        results = []
        lat1, lon1 = math.radians(latitude), math.radians(longitude)
        for row in rows:
            lat2, lon2 = math.radians(float(row["latitude"])), math.radians(float(row["longitude"]))
            dlat, dlon = lat2 - lat1, lon2 - lon1
            hav = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
            distance = 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(hav)))
            if distance <= radius_miles:
                item = self.row(row)
                item["distance_miles"] = round(distance, 2)
                results.append(item)
        results.sort(key=lambda item: item["distance_miles"])
        return results[:limit]

    def get_camera(self, cid):
        with self.conn() as c:
            r = c.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchone()
        return self.row(r) if r else None

    def all_for_check(self):
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT id,source_name,source_url FROM cameras WHERE status IS NOT 'removed'")]

    def set_status(self, cid, status):
        with self.conn() as c:
            c.execute("UPDATE cameras SET status=?,last_checked=?,updated_at=? WHERE id=?",
                      (status,now(),now(),cid))

    def stats(self):
        with self.conn() as c:
            total=c.execute("SELECT COUNT(*) FROM cameras WHERE status IS NOT 'removed'").fetchone()[0]
            online=c.execute("SELECT COUNT(*) FROM cameras WHERE status='online'").fetchone()[0]
            sources=c.execute("SELECT COUNT(DISTINCT source_name) FROM cameras WHERE status IS NOT 'removed'").fetchone()[0]
        return {"total_cameras":total,"online":online,"sources":sources}

    @staticmethod
    def row(r):
        d=dict(r)
        d["extra"]=json.loads(d.pop("extra_json") or "{}")
        return d
