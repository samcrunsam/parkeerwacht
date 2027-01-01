"""Straten uit het Wegenregister (Digitaal Vlaanderen): downloaden, en hinderzones aan straten toewijzen.

Elke hinderzone krijgt `straten`: {"Straatnaam": [[lon, lat, procent], ...]}. Elk punt ligt op de as van die
straat en staat voor ongeveer 5 meter; procent is het deel van de zone dat bij dat punt hoort.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict

API = "https://geo.api.vlaanderen.be/Wegenregister/ogc/features/v1/collections/Wegsegment/items"
LIMIT = 1000
MAX_AGE_DAYS = 7
MAX_OFF_M = 20.0   # verder dan dit van een straat: hoort bij geen straat
CELL_M = 5.0
KY = 110540.0


def _get(box) -> list[dict]:
    q = urllib.parse.urlencode({"f": "application/json", "bbox": ",".join(f"{v:.6f}" for v in box), "limit": LIMIT})
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{API}?{q}", headers={"Accept": "application/json"}), timeout=60) as r:
                return json.load(r)["features"]
        except Exception as e:  # netwerk of server
            err = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"Wegenregister niet bereikbaar: {err}")


def _tiles(box, out: dict, depth=0):
    """Haalt een vak op; zit het vol, dan in vier delen opnieuw."""
    feats = _get(box) if depth >= 2 else None
    if feats is None or (len(feats) >= LIMIT and depth < 9):
        x1, y1, x2, y2 = box
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        for b in ((x1, y1, mx, my), (mx, y1, x2, my), (x1, my, mx, y2), (mx, my, x2, y2)):
            _tiles(b, out, depth + 1)
        return
    for f in feats:
        out[f["id"]] = f


def convert(feats) -> list[list]:
    """[linkernaam, rechternaam, [[lon, lat], ...]] voor elke weg met een naam waar auto's kunnen komen."""
    rows = []
    for f in feats:
        p, g = f["properties"], f.get("geometry")
        left, right = (p.get("linkerstraatnaam") or "").strip(), (p.get("rechterstraatnaam") or "").strip()
        kind = (p.get("morfologischeWegklasse") or "").lower()
        if not g or not (left or right) or "wandel" in kind or "fiets" in kind:
            continue
        for line in [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]:
            pts = [[round(c[0], 6), round(c[1], 6)] for c in line]
            if len(pts) > 1:
                rows.append([left or right, right or left, pts])
    return rows


def load(cache: str, bbox: str) -> list[list]:
    """Straten uit de cache, hoogstens eens per week opnieuw opgehaald. Lege lijst als er niets is."""
    old = None
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as fh:
            old = json.load(fh)
        if time.time() - old["gemaakt"] < MAX_AGE_DAYS * 86400:
            return old["straten"]
    try:
        out: dict = {}
        _tiles([float(v) for v in bbox.split(",")], out)
        rows = convert(out.values())
        if not rows:
            raise RuntimeError("geen straten ontvangen")
    except Exception as e:
        print(f"  straten ophalen mislukt: {e}", file=sys.stderr)
        return old["straten"] if old else []
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump({"gemaakt": time.time(), "straten": rows}, fh, ensure_ascii=False, separators=(",", ":"))
    return rows


class Index:
    def __init__(self, rows, lat0: float):
        self.kx = math.cos(math.radians(lat0)) * 111320.0
        self.grid = defaultdict(list)
        for left, right, pts in rows:
            m = [(x * self.kx, y * KY) for x, y in pts]
            for a, b in zip(m, m[1:]):
                if a == b:
                    continue
                piece = (a[0], a[1], b[0] - a[0], b[1] - a[1], left, right)
                for i in range(int((min(a[0], b[0]) - MAX_OFF_M) // 25), int((max(a[0], b[0]) + MAX_OFF_M) // 25) + 1):
                    for j in range(int((min(a[1], b[1]) - MAX_OFF_M) // 25), int((max(a[1], b[1]) + MAX_OFF_M) // 25) + 1):
                        self.grid[i, j].append(piece)

    def nearest(self, x: float, y: float):
        """(naam, x, y) van het dichtste punt op een straatas, of None."""
        best, hit = MAX_OFF_M ** 2, None
        for ax, ay, dx, dy, left, right in self.grid.get((int(x // 25), int(y // 25)), ()):
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            px, py = ax + t * dx, ay + t * dy
            d = (x - px) ** 2 + (y - py) ** 2
            if d < best:
                best, hit = d, (left if dx * (y - ay) - dy * (x - ax) >= 0 else right, px, py)
        return hit

    def assign(self, geom: dict) -> dict:
        cells: dict = {}
        total = 0
        for x, y in _samples(geom, self.kx):
            n = self.nearest(x, y)
            if not n:
                continue
            total += 1
            key = (n[0], round(n[1] / CELL_M), round(n[2] / CELL_M))
            c = cells.setdefault(key, [n[1], n[2], 0])
            c[2] += 1
        out: dict = {}
        for (name, _, _), (x, y, k) in cells.items():
            out.setdefault(name, []).append([round(x / self.kx, 6), round(y / KY, 6), round(100 * k / total, 1)])
        return out


def _samples(geom: dict, kx: float):
    """Punten verspreid over de oppervlakte van de zone (meter)."""
    t, c = geom["type"], geom["coordinates"]
    polys = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    lines = {"Point": [[c]], "MultiPoint": [c], "LineString": [c], "MultiLineString": c}.get(t, [])
    rings_m = [[[(p[0] * kx, p[1] * KY) for p in r] for r in poly] for poly in polys]
    area = sum(abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(_loc(r[0]), _loc(r[0])[1:]))) / 2 for r in rings_m if r)
    # nooit grover dan 4 m: anders valt een straat weg uit een lang parcours
    step = min(4.0, max(1.5, math.sqrt(area / 2500)))
    for rings in rings_m:
        pts = 0
        ys = [p[1] for p in rings[0]]
        y = min(ys) + step / 2
        while y < max(ys):
            xs = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                        for r in rings for a, b in zip(r, r[1:]) if (a[1] > y) != (b[1] > y))
            for x1, x2 in zip(xs[::2], xs[1::2]):
                x = x1 + step / 2
                while x < x2:
                    pts += 1
                    yield x, y
                    x += step
            y += step
        if pts < 5:  # heel smalle zone: gebruik de rand
            yield from _along(rings[0], step)
    for line in lines:
        yield from _along([(p[0] * kx, p[1] * KY) for p in line], step)


def _loc(ring):
    x0, y0 = ring[0]
    return [(x - x0, y - y0) for x, y in ring]


def _along(line, step):
    yield line[0]
    for a, b in zip(line, line[1:]):
        n = int(math.hypot(b[0] - a[0], b[1] - a[1]) // step)
        for i in range(1, n + 1):
            yield a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
