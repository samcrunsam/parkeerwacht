"""Controleert de regel 'alleen mijn eigen straat' met een nagetekend kruispunt. Draaien: python tests/test_straten.py"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import fetch_and_notify as app  # noqa: E402
import straten  # noqa: E402

LAT, LON = 51.21, 3.22
KX, KY = math.cos(math.radians(LAT)) * 111320, 110540


def ll(x, y):
    return [LON + x / KX, LAT + y / KY]


def box(x1, y1, x2, y2):
    return {"type": "Polygon", "coordinates": [[ll(x1, y1), ll(x2, y1), ll(x2, y2), ll(x1, y2), ll(x1, y1)]]}


# Hoofdstraat loopt van west naar oost, Zijstraat vertrekt in het midden naar het noorden
ROWS = [["Hoofdstraat", "Hoofdstraat", [ll(-300, 0), ll(0, 0)]], ["Hoofdstraat", "Hoofdstraat", [ll(0, 0), ll(300, 0)]],
        ["Zijstraat", "Zijstraat", [ll(0, 0), ll(0, 200)]]]
INDEX = straten.Index(ROWS, LAT)
LOC = {"lat": ll(20, 3)[1], "lon": ll(20, 3)[0], "radius": 50, "straat": "Hoofdstraat", "pad": [[ll(-80, 0), ll(0, 0), ll(120, 0)]]}

CASES = {
    "parkeervakken naast de auto": (box(15, 2, 27, 5), True),
    "klein vak 90 m verder": (box(105, -5, 111, -2), True),
    "150 m verder in dezelfde straat": (box(165, 2, 180, 5), False),
    "zijstraat tot tegen de hoek": (box(-4, 4, 4, 100), False),
    "zijstraat tot midden op het kruispunt": (box(-4, 0, 4, 100), False),
    "hele straat afgesloten": (box(-300, -4, 300, 4), True),
    "groot evenement over alle straten": (box(-300, -50, 300, 200), True),
}

bad = 0
for name, (geom, want) in CASES.items():
    f = {"properties": {"straten": INDEX.assign(geom)}, "geometry": geom}
    got = app.relevant(LOC, f)
    bad += got != want
    print("OK  " if got == want else "FOUT", name)
loop = {"type": "Polygon", "coordinates": [box(-500, -500, 500, 500)["coordinates"][0], box(-480, -480, 480, 480)["coordinates"][0]]}
for name, got, want in (("midden in een lus is niet op het parcours", app.distance_m(LAT, LON, loop) > 400, True),
                        ("op de lus zelf wel", app.distance_m(ll(0, 490)[1], LON, loop), 0)):
    bad += got != want
    print("OK  " if got == want else "FOUT", name)
sys.exit(1 if bad else 0)
