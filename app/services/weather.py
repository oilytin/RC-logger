import json
import sqlite3
import time
import urllib.request

WEATHER_CACHE_TTL = 1200
_WEATHER_CACHE: dict[str, tuple[float, str]] = {}


def _deg_to_compass(deg: float) -> str:
    dirs = [
        "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
        "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
    ]
    return dirs[int((float(deg) % 360) / 22.5 + 0.5) % 16]


def fetch_site_weather(db: sqlite3.Connection, uid: str, location_name: str) -> str:
    loc_name = (location_name or "").strip()
    if not loc_name:
        return ""
    row = db.execute(
        """
        SELECT id, latitude, longitude FROM locations
        WHERE (owner_id = ? OR is_club_asset = 1) AND LOWER(name) = LOWER(?)
        ORDER BY archived ASC
        LIMIT 1
        """,
        (uid, loc_name),
    ).fetchone()
    if not row or row["latitude"] is None or row["longitude"] is None:
        return ""
    cache_key = f"{round(float(row['latitude']), 4)},{round(float(row['longitude']), 4)}"
    now_ts = time.monotonic()
    cached = _WEATHER_CACHE.get(cache_key)
    if cached and (now_ts - cached[0]) < WEATHER_CACHE_TTL:
        return cached[1]
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={float(row['latitude'])}&longitude={float(row['longitude'])}"
            f"&current=temperature_2m,wind_speed_10m,wind_gusts_10m,wind_direction_10m&wind_speed_unit=mph"
        )
        with urllib.request.urlopen(url, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cur = data.get("current") or {}
        wind = cur.get("wind_speed_10m")
        gusts = cur.get("wind_gusts_10m")
        wdir = cur.get("wind_direction_10m")
        temp = cur.get("temperature_2m")
        parts = []
        if wind is not None:
            w_str = f"{round(float(wind))} mph"
            if gusts is not None:
                w_str += f" (G{round(float(gusts))})"
            if wdir is not None:
                deg_i = round(float(wdir)) % 360
                w_str += f" {_deg_to_compass(deg_i)} ({deg_i}°)"
            parts.append(w_str)
        elif wdir is not None:
            deg_i = round(float(wdir)) % 360
            parts.append(f"Wind {_deg_to_compass(deg_i)} ({deg_i}°)")
        if temp is not None:
            parts.append(f"{round(float(temp))}°C")
        summary = " · ".join(parts)
        if summary:
            _WEATHER_CACHE[cache_key] = (now_ts, summary)
        return summary
    except Exception:
        return ""
