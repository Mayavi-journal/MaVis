"""Small client for the MaVis Google Apps Script API (see apps-script/Code.gs).

Settings are read from  tools/.env  (never committed to git):
    MAVIS_API_URL=https://script.google.com/macros/s/XXXX/exec
    MAVIS_API_TOKEN=the-token-printed-by-setup()
Environment variables with the same names also work (e.g. Codespaces secrets).
"""
import json, os, pathlib, time, urllib.error, urllib.request

ENV_FILE = pathlib.Path(__file__).resolve().parent / ".env"
CACHE_SECONDS = 20


class ApiError(Exception):
    pass


def _settings():
    cfg = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("MAVIS_API_URL", "MAVIS_API_TOKEN"):
        if os.environ.get(k):
            cfg[k] = os.environ[k]
    return cfg.get("MAVIS_API_URL", ""), cfg.get("MAVIS_API_TOKEN", "")


_cache = {"t": 0.0, "data": None}


def configured():
    url, token = _settings()
    return url.startswith("https://script.google.com/") and bool(token)


def call(action, **fields):
    url, token = _settings()
    if not configured():
        raise ApiError("The Google connection is not set up yet (tools/.env is missing or incomplete).")
    payload = json.dumps(dict(fields, action=action, token=token)).encode("utf-8")
    # No custom headers: Apps Script answers with a redirect that urllib follows as a GET.
    req = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise ApiError(f"Google answered with HTTP {e.code}. Check that the web app is deployed with access 'Anyone'.")
    except Exception as e:
        raise ApiError(f"Could not reach Google Apps Script: {e}")
    try:
        res = json.loads(raw)
    except ValueError:
        raise ApiError("Google did not return data. Use the Web app URL that ends in /exec, deployed with "
                       "'Execute as: Me' and 'Who has access: Anyone'. After editing Code.gs, deploy a NEW VERSION.")
    if not res.get("ok"):
        raise ApiError(res.get("message") or "The Google script reported an error.")
    if action != "snapshot":
        _cache["data"] = None          # something changed, so the next page load must fetch fresh data
    return res.get("data")


def snapshot(force=False):
    if not force and _cache["data"] is not None and time.time() - _cache["t"] < CACHE_SECONDS:
        return _cache["data"]
    data = call("snapshot")
    _cache["data"], _cache["t"] = data, time.time()
    return data


def cached_snapshot():
    """Whatever is in the cache right now (may be None). Never makes a network call."""
    if _cache["data"] is not None and time.time() - _cache["t"] < CACHE_SECONDS * 3:
        return _cache["data"]
    return None