"""Parkeerwacht Brugge - haalt hinder (parkeerverboden, afsluitingen) uit GIPOD,
schrijft docs/data.json voor de kaart en stuurt pushmeldingen via ntfy
voor de locaties die je volgt.

Alleen standaard-Python, geen extra pakketten nodig.

Omgevingsvariabelen:
  WATCH_LOCATIONS  JSON-lijst: [{"name": "Auto", "lat": 51.2, "lon": 3.22, "radius": 50,
                    "straat": "Langestraat", "pad": [[[3.22, 51.2], [3.221, 51.2]]]}]
                   Met straat en pad tellen alleen zones in dat stuk straat, anders de cirkel (radius).
  NTFY_TOPIC       geheime ntfy-topicnaam (leeg = geen meldingen)
  NTFY_SERVER      standaard https://ntfy.sh
  APP_URL          link naar je kaart (voor klikbare meldingen), optioneel
  STATE_FILE       standaard state.json (onthoudt wat al gemeld is)
  OUT_FILE         standaard docs/data.json
  STREETS_CACHE    standaard straten.json (wordt wekelijks vernieuwd)
  DAYS_AHEAD       standaard 90
  DRY_RUN=1        meldingen enkel tonen, niet versturen
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import straten

API = "https://geo.api.vlaanderen.be/GIPOD/ogc/features/v1/collections/HINDER/items"
BBOX = "3.15,51.16,3.30,51.34"  # groot-Brugge (bevat ook stukjes buurgemeenten)
PAGE_LIMIT = 1000

CAT_PARKEER = "parkeerverbod"
CAT_AFGESLOTEN = "afgesloten"
CAT_OVERIG = "overig"
NOTIFY_CATS = {CAT_PARKEER, CAT_AFGESLOTEN}

DAYS_NL = ["ma", "di", "wo", "do", "vr", "za", "zo"]


# ---------------------------------------------------------------- tijd

def parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _last_sunday(year: int, month: int) -> datetime:
    d = datetime(year, month + 1, 1, tzinfo=timezone.utc) - timedelta(days=1) if month < 12 else datetime(year, 12, 31, tzinfo=timezone.utc)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def to_brussels(dt: datetime) -> datetime:
    """UTC -> Belgische tijd (zomertijd: laatste zondag maart - laatste zondag oktober, 01:00 UTC)."""
    y = dt.year
    start = _last_sunday(y, 3).replace(hour=1)
    end = _last_sunday(y, 10).replace(hour=1)
    offset = 2 if start <= dt < end else 1
    return dt.astimezone(timezone(timedelta(hours=offset)))


def fmt(dt: datetime) -> str:
    b = to_brussels(dt)
    return f"{DAYS_NL[b.weekday()]} {b.day}/{b.month} {b.hour:02d}:{b.minute:02d}"


# ---------------------------------------------------------------- ophalen

def http_get_json(url: str, tries: int = 4) -> dict:
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/geo+json", "User-Agent": "parkeerwacht/1.0"})
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001 - API is traag/wisselvallig
            last = e
            print(f"  poging {i + 1} mislukt: {e}", file=sys.stderr)
            time.sleep(10 * (i + 1))
    raise RuntimeError(f"GIPOD niet bereikbaar: {last}")


def fetch_hinder(now: datetime, days_ahead: int) -> list[dict]:
    start = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = (now + timedelta(days=days_ahead)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {"f": "application/geo+json", "bbox": BBOX, "limit": PAGE_LIMIT, "datetime": f"{start}/{end}"}
    url = API + "?" + urllib.parse.urlencode(params)
    feats: list[dict] = []
    page = 0
    while url:
        t = time.time()
        data = http_get_json(url)
        got = data.get("features", [])
        feats.extend(got)
        print(f"  pagina {page}: {len(got)} items ({time.time() - t:.0f}s)")
        url = next((l["href"] for l in data.get("links", []) if l.get("rel") == "next"), None)
        page += 1
        if page > 30:
            break
    return feats


# ---------------------------------------------------------------- omzetten

def categorize(consequences: list[str]) -> str:
    if "Parkeerverbod" in consequences:
        return CAT_PARKEER
    if "Geen doorgang voor gemotoriseerd verkeer" in consequences or "Afgesloten in 1 rijrichting" in consequences:
        return CAT_AFGESLOTEN
    return CAT_OVERIG


def round_coords(c):
    if isinstance(c, (int, float)):
        return round(c, 6)
    return [round_coords(x) for x in c]


def simplify(f: dict) -> dict | None:
    p = f.get("properties") or {}
    g = f.get("geometry")
    if not g:
        return None
    cons = [c.strip() for c in (p.get("Consequences") or "").split(";") if c.strip()]
    desc = (p.get("HindranceDescription") or "").strip()
    return {
        "type": "Feature",
        "id": str(f.get("id")),
        "geometry": {"type": g["type"], "coordinates": round_coords(g["coordinates"])},
        "properties": {
            "gipod": p.get("HindranceGipodId"),
            "cat": categorize(cons),
            "gevolgen": cons,
            "ernstig": bool(p.get("SevereHindrance")),
            "omschrijving": desc[:400],
            "beheerder": p.get("HindranceOwner"),
            "status": p.get("HindranceStatus"),
            "start": p.get("HindranceStart"),
            "einde": p.get("HindranceEnd"),
            "aangemaakt": p.get("HindranceCreatedOn"),
            "gewijzigd": p.get("HindranceLastModifiedOn"),
        },
    }


# ---------------------------------------------------------------- geometrie

def _rings(geom: dict):
    """Geeft (ring, nummer van de polygoon) terug in lon/lat; 0 voor punten en lijnen."""
    t, c = geom["type"], geom["coordinates"]
    if t == "Point":
        yield [c], False
    elif t in ("LineString", "MultiPoint"):
        yield c, False
    elif t == "MultiLineString":
        for line in c:
            yield line, False
    elif t == "Polygon":
        for ring in c:
            yield ring, 1
    elif t == "MultiPolygon":
        for n, poly in enumerate(c, 1):
            for ring in poly:
                yield ring, n


def distance_m(lat: float, lon: float, geom: dict) -> float:
    """Afstand in meter van een punt tot een geometrie (0 als het punt erin ligt)."""
    kx = math.cos(math.radians(lat)) * 111320.0
    ky = 110540.0

    def xy(pt):
        return ((pt[0] - lon) * kx, (pt[1] - lat) * ky)

    best = float("inf")
    odd: dict = {}  # per polygoon: binnen een oneven aantal ringen = erin, binnen een gat = erbuiten
    for ring, is_poly in _rings(geom):
        pts = [xy(p) for p in ring]
        if is_poly and len(pts) >= 3:
            inside = False
            j = len(pts) - 1
            for i in range(len(pts)):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if (yi > 0) != (yj > 0) and 0 < (xj - xi) * (0 - yi) / ((yj - yi) or 1e-12) + xi:
                    inside = not inside
                j = i
            odd[is_poly] = odd.get(is_poly, False) != inside
        if len(pts) == 1:
            best = min(best, math.hypot(*pts[0]))
            continue
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            dx, dy = x2 - x1, y2 - y1
            L = dx * dx + dy * dy
            t = 0.0 if L == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / L))
            best = min(best, math.hypot(x1 + t * dx, y1 + t * dy))
    return 0.0 if any(odd.values()) else best


# ---------------------------------------------------------------- meldingen

def send_ntfy(server: str, topic: str, title: str, message: str, priority: int, tags: list[str], click: str | None, dry: bool):
    payload = {"topic": topic, "title": title, "message": message, "priority": priority, "tags": tags}
    if click:
        payload["click"] = click
    if not topic and not dry:
        return  # niets tonen: de logboeken zijn publiek
    if dry:
        print(f"  [melding] {title}\n            {message.replace(chr(10), chr(10) + '            ')}")
        return
    req = urllib.request.Request(server.rstrip("/"), data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def load_locations() -> list[dict]:
    raw = os.environ.get("WATCH_LOCATIONS", "").strip()
    if not raw:
        return []
    locs = json.loads(raw)
    out = []
    for l in locs:
        try:
            out.append({"name": str(l.get("name") or "Locatie"), "lat": float(l["lat"]), "lon": float(l["lon"]),
                        "radius": float(l.get("radius") or 50), "straat": l.get("straat"), "pad": l.get("pad") or None})
        except (KeyError, TypeError, ValueError):
            print("  ongeldige locatie overgeslagen", file=sys.stderr)
    return out


def scramble(secret: str, text: str) -> str:
    """Onleesbare afdruk voor de meldstatus: zonder de geheime topicnaam niet te herleiden tot een plek."""
    return hmac.new(secret.encode("utf-8"), text.encode("utf-8"), hashlib.sha256).hexdigest()


def relevant(loc: dict, f: dict) -> bool:
    """Ligt deze zone bij de gevolgde plek? Zelfde regel als in docs/index.html."""
    on_streets = f["properties"].get("straten")
    if not loc.get("pad") or on_streets is None:
        return distance_m(loc["lat"], loc["lon"], f["geometry"]) <= loc["radius"]
    path = {"type": "MultiLineString", "coordinates": loc["pad"]}
    near = [c for c in on_streets.get(loc["straat"], []) if distance_m(c[1], c[0], path) <= 4]
    if not near:
        return False
    lons, lats = [c[0] for c in near], [c[1] for c in near]
    length = math.hypot((max(lons) - min(lons)) * math.cos(math.radians(loc["lat"])) * 111320, (max(lats) - min(lats)) * 110540)
    # een zone in een zijstraat raakt hoogstens een paar meter van de eigen straat
    return sum(c[2] for c in near) >= 30 or length >= 15


def check_locations(features: list[dict], locs: list[dict], state: dict, now: datetime, cfg: dict) -> dict:
    new_state: dict = {}
    for loc in locs:
        loc_key = f"{loc['name']}@{loc['lat']:.5f},{loc['lon']:.5f},{loc['radius']:.0f}"
        seen_key = scramble(cfg["topic"], loc_key)
        first_time = not state.get("_seen", {}).get(seen_key)
        fresh, changed, soon = [], [], []
        for f in features:
            p = f["properties"]
            if p["cat"] not in NOTIFY_CATS:
                continue
            end = parse_dt(p["einde"])
            start = parse_dt(p["start"])
            if not end or end < now or not start:
                continue
            if not relevant(loc, f):
                continue
            key = scramble(cfg["topic"], f"{loc_key}|{f['id']}")
            version = scramble(cfg["topic"], f"{key}|{p['gewijzigd']}")
            old = state.get(key)
            entry = {"gewijzigd": version, "herinnerd": bool(old and old.get("herinnerd"))}
            if old is None:
                fresh.append(f)
            elif old.get("gewijzigd") != version:
                changed.append(f)
                entry["herinnerd"] = False
            hours_to_start = (start - now).total_seconds() / 3600
            if 0 < hours_to_start <= 36 and not entry["herinnerd"]:
                if f not in fresh and f not in changed:
                    soon.append(f)
                entry["herinnerd"] = True
            new_state[key] = entry
        new_state.setdefault("_seen", {})[seen_key] = True

        def line(f):
            p = f["properties"]
            label = "Parkeerverbod" if p["cat"] == CAT_PARKEER else "Afgesloten"
            start = parse_dt(p["start"])
            hrs = (start - now).total_seconds() / 3600
            prefix = "NU ACTIEF - " if hrs <= 0 else ("START BINNEN 36 UUR - " if hrs <= 36 else "")
            return f"{prefix}{label}: {p['omschrijving'][:120]}\n{fmt(start)} -> {fmt(parse_dt(p['einde']))}"

        def click_for(f):
            return f"{cfg['app_url']}?id={urllib.parse.quote(f['id'])}" if cfg["app_url"] else None

        groups = [("Nieuw", fresh, 4, ["warning"]), ("Gewijzigd", changed, 4, ["pencil"]), ("Binnenkort", soon, 5, ["rotating_light"])]
        if first_time and fresh:
            groups[0] = ("Huidige", fresh, 3, ["information_source"])
        for label, items, prio, tags in groups:
            if not items:
                continue
            items.sort(key=lambda f: f["properties"]["start"] or "")
            if len(items) <= 3:
                for f in items:
                    send_ntfy(cfg["server"], cfg["topic"], f"{label} bij {loc['name']}", line(f), prio, tags, click_for(f), cfg["dry"])
            else:
                body = "\n\n".join(line(f) for f in items[:8])
                if len(items) > 8:
                    body += f"\n\n... en nog {len(items) - 8}"
                send_ntfy(cfg["server"], cfg["topic"], f"{label} bij {loc['name']}: {len(items)} meldingen", body, prio, tags,
                          cfg["app_url"] or None, cfg["dry"])
    # vergeet locaties die je niet meer volgt; behoud oude _seen niet
    return new_state


# ---------------------------------------------------------------- main

def main() -> int:
    now = datetime.now(timezone.utc)
    days = int(os.environ.get("DAYS_AHEAD", "90"))
    out_file = os.environ.get("OUT_FILE", "docs/data.json")
    state_file = os.environ.get("STATE_FILE", "state.json")
    cfg = {
        "topic": os.environ.get("NTFY_TOPIC", "").strip(),
        "server": os.environ.get("NTFY_SERVER", "https://ntfy.sh"),
        "app_url": os.environ.get("APP_URL", "").strip().rstrip("/"),
        "dry": os.environ.get("DRY_RUN") == "1",
    }

    if os.environ.get("OFFLINE") == "1":  # testen zonder opnieuw op te halen
        with open(out_file, encoding="utf-8") as fh:
            feats = json.load(fh)["features"]
        print(f"OFFLINE: {len(feats)} hinderzones uit {out_file}")
    else:
        print(f"GIPOD ophalen ({days} dagen vooruit)...")
        raw = fetch_hinder(now, days)
        seen, feats = set(), []
        for f in raw:
            s = simplify(f)
            if s and s["id"] not in seen:
                seen.add(s["id"])
                feats.append(s)
        counts = {c: sum(1 for f in feats if f["properties"]["cat"] == c) for c in (CAT_PARKEER, CAT_AFGESLOTEN, CAT_OVERIG)}
        print(f"  {len(feats)} hinderzones: {counts}")
        if not feats:
            raise RuntimeError("GIPOD gaf 0 items terug: data.json niet overschreven")

        os.makedirs(os.path.dirname(out_file) or ".", exist_ok=True)
        rows = straten.load(os.environ.get("STREETS_CACHE", "straten.json"), BBOX)
        print(f"  {len(rows)} stukken straat uit het Wegenregister")
        if rows:
            index = straten.Index(rows, sum(float(v) for v in BBOX.split(",")[1::2]) / 2)
            for f in feats:
                if f["properties"]["cat"] in NOTIFY_CATS:
                    f["properties"]["straten"] = index.assign(f["geometry"])
            with open(os.path.join(os.path.dirname(out_file), "straten.json"), "w", encoding="utf-8") as fh:
                json.dump(rows, fh, ensure_ascii=False, separators=(",", ":"))
        with open(out_file, "w", encoding="utf-8") as fh:
            json.dump({"type": "FeatureCollection", "gegenereerd": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "aantallen": counts,
                       "features": feats}, fh, ensure_ascii=False, separators=(",", ":"))
        print(f"  geschreven: {out_file} ({os.path.getsize(out_file) / 1e6:.1f} MB)")

    locs = load_locations()
    if not locs:
        print("Geen WATCH_LOCATIONS ingesteld: geen meldingen.")
        return 0
    if not cfg["topic"] and not cfg["dry"]:
        print("Geen NTFY_TOPIC ingesteld: geen meldingen.")
        return 0
    state = {}
    if os.path.exists(state_file):
        with open(state_file, encoding="utf-8") as fh:
            state = json.load(fh)
    print("Gevolgde plekken controleren...")  # geen namen, aantallen of plekken: publiek logboek
    new_state = check_locations(feats, locs, state, now, cfg)
    with open(state_file, "w", encoding="utf-8") as fh:
        json.dump(new_state, fh)
    print("Klaar.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
