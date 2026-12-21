"""Creates DEMO data (invented pax names) for trying the pipeline end to end.
    python3 -I tests/make_demo.py   ->  tests/demo_attendance.csv + demo Claims/Picks/Overrides in tests/demo_sheet/
"""
import csv, datetime as dt, os, random

HERE = os.path.dirname(__file__)
rng = random.Random(27)
cat = list(csv.DictReader(open(os.path.join(HERE, "demo_sheet", "Catalog.csv"))))
aos = []
for c in cat:
    if c["source"] == "Auto" and c["rule_type"] == "event" and c["rule_params"].startswith("ao="):
        n = c["rule_params"].split(";")[0][3:]
        if n not in aos:
            aos.append(n)
PAX = {  # name: how often they show up
    "Anchor": .85, "Biscuit": .8, "Cobbler": .75, "Dipstick": .7, "Espresso": .65, "Flapjack": .6, "Gumbo": .55,
    "Hammock": .5, "Igloo": .45, "Jukebox": .4, "Kazoo": .35, "Lasso": .3, "Muffin": .25, "Nacho": .2,
    "Oyster": .15, "Pickle": .1, "Quokka": .06, "Rodeo": .03,
}
rows, eid = [], 0
d = dt.date(2027, 1, 2)
while d <= dt.date(2027, 6, 14):
    if d.weekday() != 6:
        for ao in rng.sample(aos, 3):
            eid += 1
            here = [p for p, pr in PAX.items() if rng.random() < pr * .45]
            if len(here) < 3:
                continue
            q = rng.choice(here)
            for p in here:
                rows.append({"pax": p, "date": d.isoformat(), "event_id": f"E{eid}", "ao": ao, "q": int(p == q)})
    d += dt.timedelta(days=1)
with open(os.path.join(HERE, "demo_attendance.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["pax", "date", "event_id", "ao", "q"])
    w.writeheader(); w.writerows(rows)

manual = [c for c in cat if c["source"] == "Manual"]
by_pax = {}
for r in rows:
    by_pax.setdefault(r["pax"], []).append(r)
claims, picks = [], []
for p, evs in by_pax.items():
    k = max(0, int(PAX[p] * 9) + rng.randint(-2, 2))
    for c in rng.sample(manual, min(k, len(manual))):
        e = rng.choice(evs)
        claims.append([e["date"] + " 06:30", p, c["id"], c["name"], e["date"], e["ao"], "https://example.com/slack/post", "", ""])
# one crowded workout with four manual claims, and a pick for another pax
ev = by_pax["Biscuit"][10]
for c in manual[:4]:
    claims.append([ev["date"] + " 07:00", "Biscuit", c["id"], c["name"], ev["date"], ev["ao"], "demo", "", ""])
ev2 = by_pax["Anchor"][12]
for c in manual[4:8]:
    claims.append([ev2["date"] + " 07:00", "Anchor", c["id"], c["name"], ev2["date"], ev2["ao"], "demo", "", ""])
picks.append([ev2["date"] + " 12:00", "Anchor", ev2["date"], ev2["ao"], manual[6]["id"], manual[7]["id"], manual[6]["name"], manual[7]["name"]])
claims[3][8] = "VETO"                                           # a vetoed claim
def w(name, header, data):
    with open(os.path.join(HERE, "demo_sheet", name + ".csv"), "w", newline="") as f:
        cw = csv.writer(f); cw.writerow(header); cw.writerows(data)
w("Claims", ["timestamp", "pax", "achievement_id", "achievement_name", "date", "ao", "evidence", "note", "status"], claims)
w("Picks", ["timestamp", "pax", "date", "ao", "pick1", "pick2", "pick1_name", "pick2_name"], picks)
w("Overrides", ["pax", "achievement_id", "action", "date", "note"], [["Gumbo", "A001", "veto", "", "demo: not actually there"], ["Rodeo", manual[10]["id"], "award", "2027-05-01", "demo: commissioner award"]])
print(len(rows), "attendance rows,", len(claims), "claims,", len(aos), "AOs")
