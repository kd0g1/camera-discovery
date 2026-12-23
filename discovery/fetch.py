import json


class FetchError(Exception):
    pass


def get_bytes(client, url, max_bytes, params=None):
    """GET a listing, giving up as soon as it exceeds max_bytes."""
    with client.stream("GET", url, params=params) as r:
        r.raise_for_status()
        if r.is_redirect:
            raise FetchError(f"unexpected redirect from {url}")
        body = bytearray()
        for chunk in r.iter_bytes():
            body += chunk
            if len(body) > max_bytes:
                raise FetchError(f"{url} exceeds {max_bytes} bytes")
    return bytes(body)


def get_json(client, url, max_bytes, params=None):
    return json.loads(get_bytes(client, url, max_bytes, params))
