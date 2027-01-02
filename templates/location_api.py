"""
Google-powered place search + colony lookup for India (Flask blueprint).

Setup
-----
1.  app.py:
        from location_api import location_bp
        app.register_blueprint(location_bp)

2.  Environment variable (Render > Environment):
        GOOGLE_MAPS_API_KEY = <your key>

3.  Google Cloud Console: enable these APIs for that key
        - Geocoding API          (required: colony name, place lookup, fallback search)
        - Places API (New)       (recommended: suggestions while typing, e.g. "chirriy" -> Chirriya)
    If Places API (New) is not enabled, search still works through the Geocoding API
    (the user must type the full village name).

4.  requirements.txt:  requests

Endpoints
---------
GET /api/location/search?q=chirriy&lang=en|hi
    -> {"provider": "places", "results": [{"name","sub","label","placeId"}]}
       or {"provider": "geocode", "results": [{"name","sub","label","lat","lng"}]}
GET /api/location/place?id=<placeId>&lang=en|hi
    -> {"name","area","city","tehsil","district","state","lat","lng"}
GET /api/location/reverse?lat=..&lng=..&lang=en|hi
    -> {"name","area","city","tehsil","district","state"}      (colony for a GPS point)
"""
import os
import time
from collections import defaultdict, deque

import requests
from flask import Blueprint, jsonify, request

location_bp = Blueprint("location_api", __name__)

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
AUTOCOMPLETE_URL = "https://places.googleapis.com/v1/places:autocomplete"

CACHE_TTL = 24 * 3600
SEARCH_CACHE_TTL = 3600
CACHE_MAX = 5000
LIMITS = {"reverse": 40, "search": 90, "place": 40}   # requests per IP per minute

_cache = {}
_hits = defaultdict(deque)

# Google marks Indian colonies as sublocality_level_1 / _2 / _3 or neighborhood
AREA_TYPES = ["sublocality_level_3", "sublocality_level_2", "sublocality_level_1",
              "neighborhood", "sublocality"]

# Only these kinds of places are offered while typing (no shops, roads or businesses)
GEO_TYPES = {
    "locality", "sublocality", "sublocality_level_1", "sublocality_level_2", "sublocality_level_3",
    "neighborhood", "political", "colloquial_area", "postal_town", "postal_code",
    "administrative_area_level_1", "administrative_area_level_2", "administrative_area_level_3",
    "administrative_area_level_4", "administrative_area_level_5",
}


# --------------------------------------------------------------------------- helpers
def _find(components, types):
    for t in types:
        for c in components:
            if t in c.get("types", []):
                return c.get("long_name", "")
    return ""


def extract_place(results):
    """Pick colony, city, tehsil, district and state from Google's ranked results."""
    area = city = tehsil = district = state = ""
    for res in results[:5]:
        comps = res.get("address_components", [])
        area = area or _find(comps, AREA_TYPES)
        city = city or _find(comps, ["locality"])
        tehsil = tehsil or _find(comps, ["administrative_area_level_3"])
        district = district or _find(comps, ["administrative_area_level_2"])
        state = state or _find(comps, ["administrative_area_level_1"])
    parts, seen = [], set()
    for p in (area, city or tehsil, district, state):
        if p and p.lower() not in seen:
            seen.add(p.lower())
            parts.append(p)
    return {"area": area, "city": city, "tehsil": tehsil, "district": district,
            "state": state, "name": ", ".join(parts)}


def _client_ip():
    return (request.headers.get("X-Forwarded-For", request.remote_addr) or "").split(",")[0].strip()


def _rate_limited(bucket):
    now = time.time()
    q = _hits[(bucket, _client_ip())]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= LIMITS[bucket]:
        return True
    q.append(now)
    return False


def _cache_get(key, ttl):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    return None


def _cache_put(key, value):
    if len(_cache) >= CACHE_MAX:
        _cache.clear()
    _cache[key] = (time.time(), value)


def _api_key():
    return os.environ.get("GOOGLE_MAPS_API_KEY")


def _geocode(params, key):
    """Call the classic Geocoding API. Returns (results, error_status)."""
    try:
        r = requests.get(GEOCODE_URL, params={**params, "key": key}, timeout=8)
        data = r.json()
    except Exception:
        return None, "UNREACHABLE"
    status = data.get("status")
    if status == "OK":
        return data.get("results", []), None
    if status == "ZERO_RESULTS":
        return [], None
    return None, status or "ERROR"


def _places_autocomplete(q, lang, key):
    """Places API (New). Returns a list, or None when the API is unavailable."""
    try:
        r = requests.post(
            AUTOCOMPLETE_URL,
            headers={"X-Goog-Api-Key": key, "Content-Type": "application/json"},
            json={"input": q, "includedRegionCodes": ["in"], "languageCode": lang},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        body = r.json()
    except Exception:
        return None
    out = []
    for s in body.get("suggestions", []):
        p = s.get("placePrediction")
        if not p or not p.get("placeId"):
            continue
        types = set(p.get("types", []))
        if types and not (types & GEO_TYPES):
            continue
        fmt = p.get("structuredFormat", {})
        full = p.get("text", {}).get("text", "")
        main = fmt.get("mainText", {}).get("text") or full.split(",")[0]
        out.append({"name": main, "sub": fmt.get("secondaryText", {}).get("text", ""),
                    "label": full or main, "placeId": p["placeId"]})
    return out[:8]


# --------------------------------------------------------------------------- routes
@location_bp.route("/api/location/search")
def search():
    q = (request.args.get("q") or "").strip()
    lang = "hi" if request.args.get("lang") == "hi" else "en"
    if len(q) < 3 or len(q) > 80:
        return jsonify(provider="none", results=[])
    key = _api_key()
    if not key:
        return jsonify(error="GOOGLE_MAPS_API_KEY is not set"), 503
    if _rate_limited("search"):
        return jsonify(error="too many requests"), 429

    ck = ("search", q.lower(), lang)
    cached = _cache_get(ck, SEARCH_CACHE_TTL)
    if cached is not None:
        return jsonify(cached)

    # 1) suggestions while typing (Places API New)
    suggestions = _places_autocomplete(q, lang, key)
    if suggestions:
        out = {"provider": "places", "results": suggestions}
        _cache_put(ck, out)
        return jsonify(out)

    # 2) plain address search (Geocoding API), India only
    results, err = _geocode({"address": q, "components": "country:IN", "region": "in", "language": lang}, key)
    if results is None:
        return jsonify(error=err), 502
    items = []
    for res in results[:6]:
        loc = res.get("geometry", {}).get("location", {})
        if "lat" not in loc:
            continue
        info = extract_place([res])
        first = info["area"] or info["city"] or info["tehsil"] or res.get("formatted_address", "").split(",")[0]
        sub = ", ".join(x for x in (info["tehsil"] or info["city"], info["district"], info["state"])
                        if x and x != first)
        items.append({"name": first, "sub": sub, "label": info["name"] or res.get("formatted_address", first),
                      "lat": loc["lat"], "lng": loc["lng"]})
    out = {"provider": "geocode", "results": items}
    _cache_put(ck, out)
    return jsonify(out)


@location_bp.route("/api/location/place")
def place():
    pid = (request.args.get("id") or "").strip()
    lang = "hi" if request.args.get("lang") == "hi" else "en"
    if not pid or len(pid) > 300:
        return jsonify(error="id is required"), 400
    key = _api_key()
    if not key:
        return jsonify(error="GOOGLE_MAPS_API_KEY is not set"), 503
    if _rate_limited("place"):
        return jsonify(error="too many requests"), 429

    ck = ("place", pid, lang)
    cached = _cache_get(ck, CACHE_TTL)
    if cached is not None:
        return jsonify(cached)

    results, err = _geocode({"place_id": pid, "language": lang}, key)
    if results is None:
        return jsonify(error=err), 502
    if not results:
        return jsonify(error="place not found"), 404
    loc = results[0].get("geometry", {}).get("location", {})
    if "lat" not in loc:
        return jsonify(error="place has no location"), 404
    out = extract_place(results)
    out["name"] = out["name"] or results[0].get("formatted_address", "")
    out["lat"], out["lng"] = loc["lat"], loc["lng"]
    _cache_put(ck, out)
    return jsonify(out)


@location_bp.route("/api/location/reverse")
def reverse():
    try:
        lat = float(request.args["lat"])
        lng = float(request.args["lng"])
    except (KeyError, ValueError):
        return jsonify(error="lat and lng are required numbers"), 400
    if not (6 <= lat <= 38 and 68 <= lng <= 98):
        return jsonify(error="coordinates are outside India"), 400
    key = _api_key()
    if not key:
        return jsonify(error="GOOGLE_MAPS_API_KEY is not set"), 503
    if _rate_limited("reverse"):
        return jsonify(error="too many requests"), 429

    lang = "hi" if request.args.get("lang") == "hi" else "en"
    ck = ("reverse", round(lat, 4), round(lng, 4), lang)
    cached = _cache_get(ck, CACHE_TTL)
    if cached is not None:
        return jsonify(cached)

    results, err = _geocode({"latlng": f"{lat},{lng}", "language": lang}, key)
    if results is None:
        return jsonify(error=err), 502
    out = extract_place(results)
    _cache_put(ck, out)
    return jsonify(out)
