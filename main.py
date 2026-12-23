import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from contextlib import asynccontextmanager
import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.background import BackgroundScheduler
from database.database import Database
from discovery.discovery_engine import DiscoveryEngine
from discovery.official_sources import CREDIT_LINKS
from camera.camera_checker import CameraChecker

WEB = Path(__file__).resolve().parent / "web"

cfg_path = Path("config.yaml")
if not cfg_path.exists():
    cfg_path = Path("config.example.yaml")
CONFIG = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
a, s = CONFIG.get("app", {}), CONFIG.get("schedule", {})
Path(a.get("database_path", "data/cameras.db")).parent.mkdir(parents=True, exist_ok=True)
Path(a.get("log_path", "logs/camera-discovery.log")).parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(handlers=[RotatingFileHandler(a.get("log_path", "logs/camera-discovery.log"),
                                                  maxBytes=2_000_000, backupCount=3, encoding="utf-8")],
                    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
db = Database(a.get("database_path", "data/cameras.db"))
engine, checker = DiscoveryEngine(CONFIG, db), CameraChecker(CONFIG, db)
scheduler = BackgroundScheduler()

def discover():
    try:
        engine.run()
    except Exception:
        logging.exception("Discovery failed")

def check():
    try:
        checker.check_all()
    except Exception:
        logging.exception("Availability check failed")

@asynccontextmanager
async def lifespan(app):
    scheduler.add_job(discover, "interval", hours=max(1, int(s.get("discovery_interval_hours", 6))),
                      id="discovery", replace_existing=True)
    if s.get("availability_checks_enabled", True):
        scheduler.add_job(check, "interval", hours=max(1, int(s.get("availability_check_interval_hours", 6))),
                          id="availability", replace_existing=True)
    scheduler.start()
    if s.get("run_discovery_on_start", True):
        scheduler.add_job(discover, id="initial", replace_existing=True)
    yield
    scheduler.shutdown(wait=False)

app = FastAPI(title="Camera Discovery Engine", version="1.3.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)
app.mount("/static", StaticFiles(directory=WEB), name="static")

@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/map")

@app.get("/map", include_in_schema=False)
def world_map():
    return FileResponse(WEB / "map.html")

@app.get("/map/cameras")
def map_cameras(country: str | None = None, category: str | None = None,
                status: str | None = None, source: str | None = None):
    """Every mapped camera as compact GeoJSON. Use /cameras/{id} for full details."""
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": r["id"],
         "geometry": {"type": "Point", "coordinates": [round(r["longitude"], 5), round(r["latitude"], 5)]},
         "properties": {"name": r["name"], "source": r["source_name"], "status": r["status"],
                        "category": r["category"], "country": r["country"], "location": r["location"]}}
        for r in db.map_points(country, category, status, source)]}

@app.get("/sources")
def sources():
    return [{**x, "credit_url": CREDIT_LINKS.get(x["name"])} for x in db.source_counts()]

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/cameras")
def cameras(country: str | None = None, category: str | None = None,
            status: str | None = None, limit: int = Query(100, ge=1, le=1000),
            offset: int = Query(0, ge=0), source: str | None = None):
    return db.list_cameras(country, category, status, limit, offset, source)

# Keep this route above /cameras/{camera_id}, so "nearby" is not treated as an ID.
@app.get("/cameras/nearby")
def nearby_cameras(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    radius_miles: float = Query(..., gt=0, le=12450),
    category: str | None = None,
    country: str | None = None,
    status: str | None = None,
    source: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
):
    return db.nearby_cameras(latitude, longitude, radius_miles,
                             country=country, category=category, status=status,
                             source=source, limit=limit)

@app.get("/cameras/online")
def online(limit: int = Query(100, ge=1, le=1000)):
    return db.list_cameras(status="online", limit=limit)

@app.get("/cameras/{camera_id}")
def camera(camera_id: str):
    result = db.get_camera(camera_id)
    if not result:
        raise HTTPException(404, "Camera not found")
    return result

@app.get("/stats")
def stats():
    return db.stats()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=a.get("host", "0.0.0.0"), port=int(a.get("port", 8000)))
