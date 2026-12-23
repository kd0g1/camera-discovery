import logging
import time
from urllib.parse import quote
import httpx
from database.database import now
from discovery.fetch import FetchError, get_json

log = logging.getLogger(__name__)
API = "https://livetrafficcam.com/api/cams.json"
PAGE_CAP = 200  # The API returns at most this many cameras per state.
STATUS = {"live": "online", "stale": "stale", "dead": "offline"}
STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
          "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY").split()

def _coord(value, low, high):
    try:
        n = float(value)
        return n if low <= n <= high else None
    except (TypeError, ValueError):
        return None

def import_livetrafficcam(config, db):
    cfg = (config.get("providers") or {}).get("livetrafficcam") or {}
    if not cfg.get("enabled", False):
        return 0
    states = cfg.get("states", ["MA"])
    if isinstance(states, str):
        states = [states]
    if any(str(x).strip().upper() == "ALL" for x in states):
        # Caltrans lists California's cameras directly and in full; avoid duplicates.
        caltrans = ((config.get("providers") or {}).get("caltrans") or {}).get("enabled", False)
        states = [x for x in STATES if not (x == "CA" and caltrans)]
    net = config.get("network", {})
    headers = {
        "User-Agent": net.get("user_agent", "CameraDiscoveryEngine/1.1 (public metadata catalogue)"),
        "Accept": "application/json",
    }
    saved = 0
    with httpx.Client(timeout=net.get("request_timeout_seconds", 20),
                      follow_redirects=False, headers=headers) as client:
        for n, state_value in enumerate(states):
            if n:
                time.sleep(1)  # Stay well within the provider's limits.
            state = str(state_value).strip().upper()
            if len(state) != 2 or not state.isalpha():
                log.warning("Skipping invalid state code: %r", state_value)
                continue
            try:
                started = now()
                payload = get_json(client, API, int(net.get("max_catalogue_bytes", 2_000_000)), {"state": state})
                records = payload if isinstance(payload, list) else payload.get("cams", payload.get("cameras"))
                if not isinstance(records, list):
                    log.warning("Unexpected LiveTrafficCam response for %s", state)
                    continue
                items = []
                for raw in records[:int(net.get("max_cameras_per_source", 5000))]:
                    if not isinstance(raw, dict) or raw.get("id") is None:
                        continue
                    lat = _coord(raw.get("lat", raw.get("latitude")), -90, 90)
                    lon = _coord(raw.get("lng", raw.get("longitude")), -180, 180)
                    if lat is None or lon is None:
                        continue
                    camera_id = str(raw["id"])
                    # Stable per-camera catalogue key; the fragment is not sent in HTTP requests.
                    record_url = f"{API}?state={quote(state)}#camera-{quote(camera_id)}"
                    official = raw.get("official_url")
                    if not isinstance(official, str) or not official.startswith("https://"):
                        official = None
                    route = raw.get("route")
                    location = ", ".join(str(x) for x in (route, state) if x)
                    extra = {
                        "provider": "LiveTrafficCam",
                        "provider_camera_id": camera_id,
                        "provider_live_status": raw.get("live_status"),
                        "provider_last_live_at": raw.get("last_live_at"),
                        "official_agency_url": official,
                        "attribution": raw.get("attribution"),
                        "provider_image_path": raw.get("image"),
                    }
                    items.append({
                        "name": str(raw.get("name") or f"LiveTrafficCam {camera_id}")[:250],
                        "source_name": "LiveTrafficCam",
                        "source_url": record_url,
                        "stream_url": None,
                        "view_url": official,
                        "status": STATUS.get(raw.get("live_status"), "unknown"),
                        "category": "aviation" if "FAA" in str(raw.get("attribution")) else "traffic",
                        "country": "US",
                        "location": location,
                        "latitude": lat,
                        "longitude": lon,
                        "description": "Public traffic-camera metadata. See official agency link for the camera view.",
                        "stream_format": None,
                        "hostname": "livetrafficcam.com",
                        "public_ip": None,
                        "extra": extra,
                    })
                db.upsert_many(items)
                saved += len(items)
                # A capped response is only a sample, so absence from it means nothing.
                if items and len(records) < PAGE_CAP:
                    db.mark_missing("LiveTrafficCam", f"{API}?state={quote(state)}#", started)
            except (httpx.HTTPError, FetchError, ValueError) as exc:
                log.warning("LiveTrafficCam import failed for %s: %s", state, exc)
            except Exception:
                log.exception("Unexpected LiveTrafficCam import error for %s", state)
    log.info("LiveTrafficCam imported %d camera records", saved)
    return saved
