"""
Normalise browser origins coming from environment variables (e.g. the evaluator's {ui_url}).

- Browsers send an Origin as "scheme://host[:port]" with no path. django-cors-headers refuses
  to start if a configured origin has a path or a trailing slash (corsheaders.E014), so
  "http://127.0.0.1:5173/" is reduced to "http://127.0.0.1:5173".
- "localhost" and "127.0.0.1" are different origins to a browser. For local addresses we also
  allow the twin, so opening the UI either way works.
"""

import re
from urllib.parse import urlsplit

LOCAL_TWINS = {"localhost": "127.0.0.1", "127.0.0.1": "localhost"}
VALID_HOST = re.compile(r"^[a-z0-9.-]+$")  # rejects junk such as an unreplaced "{ui_url}"


def normalize_origins(values: list[str]) -> list[str]:
    origins: list[str] = []

    def add(origin: str) -> None:
        if origin not in origins:
            origins.append(origin)

    for raw in values:
        value = raw.strip()
        if not value:
            continue
        if "://" not in value:
            value = f"http://{value}"
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        if not parts.scheme or not VALID_HOST.match(host):
            continue  # not a usable origin (e.g. an unreplaced placeholder)
        try:
            port = f":{parts.port}" if parts.port else ""
        except ValueError:  # non-numeric port
            continue
        scheme = parts.scheme.lower()
        add(f"{scheme}://{host}{port}")
        if host in LOCAL_TWINS:
            add(f"{scheme}://{LOCAL_TWINS[host]}{port}")
    return origins
