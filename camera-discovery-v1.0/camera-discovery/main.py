import logging
from pathlib import Path
from contextlib import asynccontextmanager
import yaml
from fastapi import FastAPI, HTTPException, Query
from apscheduler.schedulers.background import BackgroundScheduler
from database.database import Database
from discovery.discovery_engine import DiscoveryEngine
from camera.camera_checker import CameraChecker

cfg_path = Path("config.yaml")
if not cfg_path.exists():
    cfg_path = Path("config.example.yaml")
CONFIG = yaml.safe_load(cfg_path.read_text()) or {}
a, s = CONFIG.get("app", {}), CONFIG.get("schedule", {})
Path(a.get("database_path", "data/cameras.db")).parent.mkdir(parents=True, exist_ok=True)
Path(a.get("log_path", "logs/camera-discovery.log")).parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(filename=a.get("log_path", "logs/camera-discovery.log"),
                    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
db = Database(a.get("database_path", "data/cameras.db"))
engine, checker = DiscoveryEngine(CONFIG, db), CameraChecker(CONFIG, db)
scheduler = BackgroundScheduler()

def discover():
    try: engine.run()
    except Exception: logging.exception("Discovery failed")

def check():
    try: checker.check_all()
    except Exception: logging.exception("Availability check failed")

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

app = FastAPI(title="Camera Discovery Engine", version="1.0.0", lifespan=lifespan)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/cameras")
def cameras(country: str | None = None, category: str | None = None,
            status: str | None = None, limit: int = Query(100, ge=1, le=1000),
            offset: int = Query(0, ge=0)):
    return db.list_cameras(country, category, status, limit, offset)

@app.get("/cameras/online")
def online(limit: int = Query(100, ge=1, le=1000)):
    return db.list_cameras(status="online", limit=limit)

@app.get("/cameras/{camera_id}")
def camera(camera_id: str):
    result = db.get_camera(camera_id)
    if not result: raise HTTPException(404, "Camera not found")
    return result

@app.get("/stats")
def stats():
    return db.stats()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=a.get("host", "0.0.0.0"), port=int(a.get("port", 8000)))
