import logging
import socket
import ipaddress
from urllib.parse import urlparse
import httpx
from discovery.official_sources import MANAGED

log = logging.getLogger(__name__)

class CameraChecker:
    def __init__(self, config, db):
        self.config, self.db = config, db
        self.net = config.get("network", {})
        self.allow = {s.get("name"): set(s.get("allowed_hosts", [])) for s in config.get("sources") or []}

    def safe(self, camera):
        p = urlparse(camera["source_url"])
        hosts = {h.lower() for h in self.allow.get(camera["source_name"], set())}
        if p.scheme != "https" or not p.hostname or p.hostname.lower() not in hosts:
            return False
        try:
            return any(ipaddress.ip_address(x[4][0]).is_global
                       for x in socket.getaddrinfo(p.hostname, 443, type=socket.SOCK_STREAM))
        except (OSError, ValueError):
            return False

    def check_all(self):
        headers = {"User-Agent": self.net.get("user_agent", "CameraDiscoveryEngine/1.1")}
        for item in self.db.all_for_check():
            # These providers' own status describes the individual camera. A HEAD request
            # to its shared catalogue endpoint would not verify that camera's feed.
            if item["source_name"] in MANAGED:
                continue
            cam = self.db.get_camera(item["id"])
            if not self.safe(cam):
                self.db.set_status(item["id"], "unverified")
                continue
            try:
                with httpx.Client(timeout=self.net.get("request_timeout_seconds", 15),
                                  follow_redirects=False, headers=headers) as client:
                    r = client.head(cam["source_url"])
                status = "online" if 200 <= r.status_code < 400 else "offline"
            except Exception:
                status = "offline"
            self.db.set_status(item["id"], status)
