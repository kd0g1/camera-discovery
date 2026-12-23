import json
import sqlite3

import httpx
import pytest

from camera.camera_checker import CameraChecker
from database.database import Database
from discovery import official_sources as official, public_sources as ltc
from discovery.discovery_engine import DiscoveryEngine
from discovery.fetch import FetchError, get_bytes


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "cams.db"))


def cam(url, **kw):
    return {"name": "n", "source_name": "S", "source_url": url, "latitude": 1.0, "longitude": 2.0, **kw}


def serve(monkeypatch, handler):
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    monkeypatch.setattr(ltc.time, "sleep", lambda s: None)


def test_v12_database_is_upgraded_and_kept(tmp_path):
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE cameras (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, source_name TEXT NOT NULL, source_url TEXT NOT NULL,
      stream_url TEXT, category TEXT, country TEXT, location TEXT, latitude REAL, longitude REAL,
      description TEXT, stream_format TEXT, hostname TEXT, public_ip TEXT, status TEXT DEFAULT 'unknown',
      last_checked TEXT, discovered_at TEXT NOT NULL, updated_at TEXT NOT NULL, extra_json TEXT,
      UNIQUE(source_name, source_url))""")
    c.execute("INSERT INTO cameras (id,name,source_name,source_url,discovered_at,updated_at) "
              "VALUES ('keep','old','S','https://x/1','2026-01-01','2026-01-01')")
    c.commit(); c.close()
    Database(str(path))
    db = Database(str(path))
    assert db.upsert(cam("https://x/1", name="new")) == "keep"
    got = db.get_camera("keep")
    assert (got["name"], got["discovered_at"]) == ("new", "2026-01-01")


def test_status_and_removal(db):
    cid = db.upsert(cam("https://x/a#1"))
    db.set_status(cid, "online")
    db.upsert(cam("https://x/a#1"))
    assert db.get_camera(cid)["status"] == "online"
    other = db.upsert(cam("https://x/b#1"))
    db.mark_missing("S", "https://x/a#", "9999")
    assert db.get_camera(cid)["status"] == "removed"
    assert [c["id"] for c in db.list_cameras()] == [other]
    assert [c["id"] for c in db.nearby_cameras(1, 2, 5)] == [other]
    assert len(db.map_points()) == db.stats()["total_cameras"] == 1
    db.upsert(cam("https://x/a#1", status="offline"))
    assert db.get_camera(cid)["status"] == "offline"


def test_livetrafficcam(monkeypatch, db):
    def raw(i, status="live"):
        return {"id": i, "name": f"c{i}", "lat": 42, "lng": -71, "live_status": status,
                "official_url": "https://agency.example/", "attribution": "Camera: MassDOT"}
    reply = {"cams": [raw(1), raw(2, "stale"), raw(3, "dead")]}
    serve(monkeypatch, lambda req: httpx.Response(200, json=reply))
    cfg = {"providers": {"livetrafficcam": {"enabled": True, "states": ["MA"]}}}
    assert ltc.import_livetrafficcam(cfg, db) == 3
    assert {c["name"]: c["status"] for c in db.list_cameras()} == {"c1": "online", "c2": "stale", "c3": "offline"}
    assert db.list_cameras()[0]["source_url"].startswith(ltc.API + "?state=MA#camera-")
    reply["cams"] = [raw(1)]
    ltc.import_livetrafficcam(cfg, db)
    assert db.stats()["total_cameras"] == 1
    # A full page is only a sample, so nothing may be dropped.
    reply["cams"] = [raw(i) for i in range(1000, 1200)]
    ltc.import_livetrafficcam(cfg, db)
    assert db.stats()["total_cameras"] == 201


def test_all_states_skips_california_when_caltrans_is_on(monkeypatch, db):
    seen = []
    serve(monkeypatch, lambda req: seen.append(req.url.params["state"]) or httpx.Response(200, json={"cams": []}))
    providers = {"livetrafficcam": {"enabled": True, "states": ["ALL"]}, "caltrans": {"enabled": True}}
    ltc.import_livetrafficcam({"providers": providers}, db)
    assert len(seen) == 49 and "CA" not in seen


SAMPLES = {
    "caltrans": {"data": [{"cctv": {"location": {"locationName": "I-5", "latitude": "37", "longitude": "-122"},
                 "inService": "false", "imageData": {"static": {"currentImageURL": "https://c/i/a.jpg"}}}}]},
    "tfl": [{"id": "J1", "commonName": "A1", "lat": 51.5, "lon": -0.1, "additionalProperties": [
             {"key": "available", "value": "false"}, {"key": "imageUrl", "value": "https://t/1.jpg"}]}],
    "digitraffic": {"features": [{"id": "C1", "geometry": {"coordinates": [24, 60, 0]}, "properties": {
                    "name": "vt2_X", "collectionStatus": "REMOVED_TEMPORARILY",
                    "presets": [{"id": "C101", "inCollection": True}]}}]},
    "hong_kong": "<image-list><image><key>H1</key><description>Rd</description><latitude>22.2</latitude>"
                 "<longitude>114.1</longitude><url>https://h/H1.JPG</url></image></image-list>",
    "singapore": {"items": [{"cameras": [{"camera_id": "9", "location": {"latitude": 1.4, "longitude": 103.7}}]}]},
    "new_zealand": "<response><camera><id>7</id><name>SH1</name><latitude>-43</latitude><longitude>171</longitude>"
                   "<imageUrl>/camera/7.jpg</imageUrl><offline>true</offline></camera></response>",
}


@pytest.mark.parametrize("key", official.OFFICIAL)
def test_official_parsers(key):
    sample = SAMPLES[key]
    body = (sample if isinstance(sample, str) else json.dumps(sample)).encode()
    source, urls, parse, _ = official.OFFICIAL[key]
    [item] = list(parse(body, urls[0]))
    assert item["source_name"] == source and item["source_url"].startswith(urls[0] + "#")
    assert item["view_url"].startswith("https://") and item["extra"]["attribution"]
    assert item["status"] == {"hong_kong": "unknown", "singapore": "online"}.get(key, "offline")


def test_one_broken_source_does_not_stop_the_rest(monkeypatch, db):
    def handler(req):
        if "tfl" in req.url.host:
            return httpx.Response(500)
        return httpx.Response(200, json=SAMPLES["digitraffic"])
    serve(monkeypatch, handler)
    cfg = {"providers": {"tfl": {"enabled": True}, "digitraffic": {"enabled": True}}, "sources": None}
    assert DiscoveryEngine(cfg, db).run() == 1


def test_oversized_listing_is_refused():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 50))) as c:
        with pytest.raises(FetchError):
            get_bytes(c, "https://x/", 49)


def test_generic_source_keeps_its_host_allowlist(monkeypatch, db):
    records = [{"name": "ok", "source_url": "https://good.example/1"}, {"name": "no", "source_url": "https://bad.example/1"}]
    serve(monkeypatch, lambda req: httpx.Response(200, json={"cameras": records}))
    monkeypatch.setattr("discovery.discovery_engine.public_ip", lambda h: None)
    src = {"name": "G", "catalogue_url": "https://good.example/list", "allowed_hosts": ["good.example"]}
    assert DiscoveryEngine({"sources": [src]}, db).run() == 1
    assert db.list_cameras()[0]["name"] == "ok"


def test_checker_leaves_provider_status_alone(db):
    cid = db.upsert({**cam("https://x/1", status="online"), "source_name": "Caltrans"})
    CameraChecker({}, db).check_all()
    assert db.get_camera(cid)["status"] == "online"


def test_api(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("schedule: {run_discovery_on_start: false}\n")
    monkeypatch.chdir(tmp_path)
    import main
    from fastapi.testclient import TestClient
    main.db.upsert({**cam("https://x/1", status="online"), "source_name": "Caltrans"})
    with TestClient(main.app) as client:
        [f] = client.get("/map/cameras").json()["features"]
        assert f["geometry"]["coordinates"] == [2.0, 1.0]
        assert client.get("/map/cameras?status=offline").json()["features"] == []
        assert client.get(f"/cameras/{f['id']}").json()["status"] == "online"
        assert client.get("/cameras/nearby?latitude=1&longitude=2&radius_miles=1").json()[0]["distance_miles"] == 0
        assert len(client.get("/cameras/online").json()) == 1
        assert client.get("/sources").json()[0]["credit_url"].startswith("https://")
        assert "map.js" in client.get("/").text
        for path in ("map.js", "map.css", "vendor/leaflet.js", "vendor/leaflet.markercluster.js"):
            assert client.get("/static/" + path).status_code == 200
