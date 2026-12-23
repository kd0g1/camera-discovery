import ipaddress
import socket
import logging
from urllib.parse import urlparse
import httpx
from discovery.fetch import get_json
from discovery.official_sources import import_official
from discovery.public_sources import import_livetrafficcam

log = logging.getLogger(__name__)

def public_ip(host):
    try:
        for ans in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
            ip = ans[4][0]
            if ipaddress.ip_address(ip).is_global:
                return ip
    except (OSError, ValueError):
        pass
    return None

class DiscoveryEngine:
    def __init__(self, config, db):
        self.config, self.db = config, db
        self.net = config.get("network", {})

    @staticmethod
    def allowed(url, hosts):
        p = urlparse(url or "")
        return p.scheme == "https" and p.hostname and p.hostname.lower() in {h.lower() for h in hosts}

    def run(self):
        count = import_livetrafficcam(self.config, self.db)
        count += import_official(self.config, self.db)
        for src in self.config.get("sources") or []:
            name, url, hosts = src.get("name"), src.get("catalogue_url"), src.get("allowed_hosts", [])
            if not name or not self.allowed(url, hosts):
                log.warning("Skipping source with invalid URL/host allowlist: %s", name)
                continue
            try:
                with httpx.Client(timeout=self.net.get("request_timeout_seconds", 15),
                                  follow_redirects=False,
                                  headers={"User-Agent": self.net.get("user_agent", "CameraDiscoveryEngine/1.1")}) as client:
                    payload = get_json(client, url, self.net.get("max_catalogue_bytes", 2_000_000))
                records = payload.get("cameras", [])[:self.net.get("max_cameras_per_source", 5000)]
                items = [x for x in (self.normalise(raw, name, hosts) for raw in records) if x]
                self.db.upsert_many(items)
                count += len(items)
            except Exception:
                log.exception("Source failed: %s", name)
        log.info("Processed %d camera records", count)
        return count

    def normalise(self, raw, name, hosts):
        if not isinstance(raw, dict):
            return None
        page, stream = raw.get("source_url"), raw.get("stream_url")
        if not self.allowed(page, hosts):
            return None
        if stream and not self.allowed(stream, hosts):
            stream = None
        host = urlparse(page).hostname.lower()
        lat, lon = raw.get("latitude"), raw.get("longitude")
        try:
            lat = float(lat) if lat is not None else None
            lon = float(lon) if lon is not None else None
            if lat is not None and not -90 <= lat <= 90: lat = None
            if lon is not None and not -180 <= lon <= 180: lon = None
        except (TypeError, ValueError):
            lat = lon = None
        known = {"name","source_url","stream_url","category","country","location","latitude","longitude","description","stream_format"}
        return {
            "name": str(raw.get("name") or "Unnamed public camera")[:250],
            "source_name": name, "source_url": page, "stream_url": stream,
            "category": raw.get("category"), "country": raw.get("country"),
            "location": raw.get("location"), "latitude": lat, "longitude": lon,
            "description": str(raw.get("description") or "")[:2000],
            "stream_format": raw.get("stream_format"), "hostname": host,
            "public_ip": public_ip(host),
            "extra": {k:v for k,v in raw.items() if k not in known},
        }
