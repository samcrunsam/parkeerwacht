"""Vergelijkt app en script op de proefplekken van test_app.mjs, en de eigen straat met de oude cirkel."""
import json
import math
import os
import sys
from datetime import datetime, timezone

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "scripts"))
import fetch_and_notify as app  # noqa: E402

feats = json.load(open(os.path.join(here, "..", "docs", "data.json"), encoding="utf-8"))["features"]
locs = json.load(open(os.path.join(here, "plekken.json"), encoding="utf-8"))
now = datetime.now(timezone.utc)
feats = [f for f in feats if f["properties"]["cat"] in app.NOTIFY_CATS and app.parse_dt(f["properties"]["einde"]) >= now]
bad = old_n = new_n = too_long = missed = 0


def covered(loc, f):
    """Hoeveel meter van het gevolgde stuk straat ligt echt binnen de zone (onafhankelijk nagerekend)."""
    n = 0
    for line in loc.get("pad") or []:
        for a, b in zip(line, line[1:]):
            k = int(math.hypot((b[0] - a[0]) * 69800, (b[1] - a[1]) * 110540) // 2)
            n += sum(2 for i in range(k) if app.distance_m(a[1] + (b[1] - a[1]) * i / k, a[0] + (b[0] - a[0]) * i / k, f["geometry"]) == 0)
    return n


for loc in locs:
    new = [f for f in feats if app.relevant(loc, f)]
    old = [f for f in feats if app.distance_m(loc["lat"], loc["lon"], f["geometry"]) <= 50]
    old_n, new_n = old_n + len(old), new_n + len(new)
    if abs(len(new) - loc["app"]) > 0:
        bad += 1
        print("FOUT verschil app/script:", loc["name"], loc["app"], len(new))
    for f in feats:
        if f not in new and covered(loc, f) >= 25:
            missed += 1
            print("FOUT gemist:", loc["straat"], covered(loc, f), "m |", f["properties"]["omschrijving"][:80].replace("\n", " "))
    far = max((math.hypot((x - loc["lon"]) * 69800, (y - loc["lat"]) * 110540) for line in loc.get("pad") or [] for x, y in line), default=0)
    too_long += far > loc.get("afstand", 50) + 45
    if loc.get("pad") and len(old) != len(new) and loc["name"][-1] in "0369":
        print(f"{loc['straat']}: cirkel {len(old)}, eigen straat {len(new)}")
        for label, group in (("  weg ", [f for f in old if f not in new]), ("  blijft", [f for f in new if f in old]), ("  nieuw", [f for f in new if f not in old])):
            for f in group[:3]:
                on = f["properties"].get("straten") or {}
                print(label, "| ligt in:", ", ".join(f"{k} {sum(c[2] for c in v):.0f}%" for k, v in list(on.items())[:4]), "|", f["properties"]["omschrijving"][:70].replace("\n", " "))
print(f"Totaal {len(locs)} plekken: cirkel {old_n} meldingen, eigen straat {new_n}. Te lange paden: {too_long}. Gemist: {missed}")
sys.exit(1 if bad or too_long or missed else 0)
