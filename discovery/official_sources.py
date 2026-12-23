"""Government open-data camera listings.

Each parser turns one provider's listing into catalogue records. Only listing
metadata is fetched: image and video links are stored, never requested.
"""
import json
import logging
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx

from database.database import now
from discovery.fetch import get_bytes

log = logging.getLogger(__name__)
MAX_BYTES = 10_000_000


def coord(value, limit):
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if -limit <= n <= limit else None


def https(url):
    return url if isinstance(url, str) and url.startswith("https://") else None


def record(source, key, name, lat, lon, country, location, status, view_url, attribution, **extra):
    lat, lon = coord(lat, 90), coord(lon, 180)
    if lat is None or lon is None or (lat == 0 and lon == 0):
        return None
    return {
        "name": str(name or "Unnamed public camera").strip()[:250], "source_name": source,
        "source_url": key, "view_url": https(view_url), "category": "traffic",
        "country": country, "location": location, "latitude": lat, "longitude": lon,
        "description": "Public traffic camera listed by its operating agency.",
        "hostname": key.split("/")[2], "status": status,
        "extra": {"attribution": attribution, **extra},
    }


def parse_caltrans(body, url):
    for entry in json.loads(body)["data"]:
        c = entry["cctv"]
        loc, image = c["location"], c["imageData"]["static"].get("currentImageURL")
        if not https(image):
            continue
        place = ", ".join(x for x in (loc.get("nearbyPlace"), loc.get("route"), "CA") if x)
        # The image address identifies a camera; the listing's index is only its position.
        yield record("Caltrans", f"{url}#{quote(image.rsplit('/', 1)[-1])}", loc.get("locationName"),
                     loc.get("latitude"), loc.get("longitude"), "US", place,
                     "online" if c.get("inService") == "true" else "offline", image,
                     "Camera: Caltrans", direction=loc.get("direction"))


def parse_tfl(body, url):
    for c in json.loads(body):
        props = {p.get("key"): p.get("value") for p in c.get("additionalProperties", [])}
        yield record("Transport for London", f"{url}#{quote(c['id'])}", c.get("commonName"),
                     c.get("lat"), c.get("lon"), "GB", "London",
                     "online" if props.get("available") == "true" else "offline",
                     props.get("imageUrl"), "Powered by TfL Open Data", direction=props.get("view"))


def parse_digitraffic(body, url):
    for f in json.loads(body)["features"]:
        p, point = f["properties"], f["geometry"]["coordinates"]
        presets = [x["id"] for x in p.get("presets", []) if x.get("inCollection")]
        live = p.get("collectionStatus") == "GATHERING" and presets
        view = f"https://weathercam.digitraffic.fi/{quote(presets[0])}.jpg" if presets else None
        yield record("Digitraffic Finland", f"{url}#{quote(f['id'])}",
                     str(p.get("name") or f["id"]).replace("_", " "), point[1], point[0], "FI", "Finland",
                     "online" if live else "offline", view,
                     "Source: Fintraffic / digitraffic.fi, license CC 4.0 BY")


def parse_hong_kong(body, url):
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise ValueError("unexpected DTD in listing")
    for c in ET.fromstring(body).iter("image"):
        t = c.findtext
        # The listing has no status field.
        yield record("Hong Kong Transport Department", f"{url}#{quote(t('key') or '')}", t("description"),
                     t("latitude"), t("longitude"), "HK", ", ".join(x for x in (t("district"), t("region")) if x),
                     "unknown", t("url"), "Transport Department, Hong Kong SAR Government / DATA.GOV.HK")


def parse_singapore(body, url):
    items = json.loads(body)["items"]
    for c in items[0]["cameras"] if items else []:
        # Image links expire within minutes, so link to the agency's camera page.
        yield record("Singapore LTA", f"{url}#{quote(str(c['camera_id']))}", f"Traffic camera {c['camera_id']}",
                     c["location"]["latitude"], c["location"]["longitude"], "SG", "Singapore", "online",
                     "https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html",
                     "Contains information from Traffic Images, data.gov.sg, Singapore Open Data Licence v1.0")


def parse_new_zealand(body, url):
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise ValueError("unexpected DTD in listing")
    for c in ET.fromstring(body).iter("camera"):
        t = c.findtext
        down = "true" in (t("offline"), t("underMaintenance"))
        yield record("NZ Transport Agency", f"{url}#{quote(t('id') or '')}", t("name"), t("latitude"),
                     t("longitude"), "NZ", ", ".join(x for x in (t("highway"), "New Zealand") if x),
                     "offline" if down else "online", "https://trafficnz.info" + (t("imageUrl") or ""),
                     "NZ Transport Agency Waka Kotahi", direction=t("direction"))


# config key -> (catalogue source name, listing URLs, parser, credit link)
OFFICIAL = {
    "caltrans": ("Caltrans",
                 [f"https://cwwp2.dot.ca.gov/data/d{d}/cctv/cctvStatusD{d:02d}.json" for d in range(1, 13)],
                 parse_caltrans, "https://cwwp2.dot.ca.gov/documentation/cctv/cctv.htm"),
    "tfl": ("Transport for London", ["https://api.tfl.gov.uk/Place/Type/JamCam"], parse_tfl,
            "https://tfl.gov.uk/corporate/terms-and-conditions/transport-data-service"),
    "digitraffic": ("Digitraffic Finland", ["https://tie.digitraffic.fi/api/weathercam/v1/stations"],
                    parse_digitraffic, "https://www.digitraffic.fi/en/terms-of-service/"),
    "hong_kong": ("Hong Kong Transport Department",
                  ["https://static.data.gov.hk/td/traffic-snapshot-images/code/Traffic_Camera_Locations_En.xml"],
                  parse_hong_kong, "https://data.gov.hk/en/terms-and-conditions"),
    "singapore": ("Singapore LTA", ["https://api.data.gov.sg/v1/transport/traffic-images"], parse_singapore,
                  "https://data.gov.sg/open-data-licence"),
    "new_zealand": ("NZ Transport Agency", ["https://trafficnz.info/service/traffic/rest/4/cameras/all"],
                    parse_new_zealand, "https://nzta.govt.nz/traffic-and-travel-information/use-our-data/terms-of-use"),
}

# Sources that report each camera's status themselves, so the HEAD checker skips them.
MANAGED = {"LiveTrafficCam"} | {v[0] for v in OFFICIAL.values()}
CREDIT_LINKS = {"LiveTrafficCam": "https://livetrafficcam.com/"} | {v[0]: v[3] for v in OFFICIAL.values()}


def import_official(config, db):
    providers, net = config.get("providers") or {}, config.get("network") or {}
    limit = int(net.get("max_cameras_per_source", 5000))
    total = 0
    headers = {"User-Agent": net.get("user_agent", "CameraDiscoveryEngine/1.3 (public metadata catalogue)")}
    with httpx.Client(timeout=net.get("request_timeout_seconds", 20), follow_redirects=False,
                      headers=headers) as client:
        for key, (source, urls, parse, _) in OFFICIAL.items():
            if not (providers.get(key) or {}).get("enabled", False):
                continue
            saved = 0
            for url in urls:
                try:
                    started = now()
                    items = [x for x in parse(get_bytes(client, url, MAX_BYTES), url) if x]
                    db.upsert_many(items[:limit])
                    saved += len(items[:limit])
                    if 0 < len(items) <= limit:
                        db.mark_missing(source, url + "#", started)
                except Exception as exc:
                    log.warning("%s import failed for %s: %s: %s", source, url, type(exc).__name__, exc)
            log.info("%s imported %d camera records", source, saved)
            total += saved
    return total
