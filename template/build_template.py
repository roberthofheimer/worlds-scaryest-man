#!/usr/bin/env python3
"""Builds the 2027 Google Sheet template (xlsx) and CSV copies of its tabs.

    python template/build_template.py template/seed2026.json template/ tests/demo_sheet/

seed2026.json is the 2026 Achievements grid parsed by the one-off extraction step (columns + points).
"""
import csv
import json
import os
import sys

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine.rules import RULE_TYPES  # noqa: E402

CATALOG_COLS = ["id", "name", "tier", "category", "points", "source", "start_date", "end_date",
                "active", "rule_type", "rule_params", "notes"]
START, END = "2027-01-01", "2027-12-31"


def fix_year(s):
    return (s.replace("2026", "2027").replace("first FNG of 2025", "first FNG of 2027")
             .replace("this year's election", "this year's election"))


# 2026 spreadsheet name -> AO name exactly as it appears in attendance.parquet (checked against the 2026-12-21 setup log)
AO_ALIAS = {
    "Accelerator": "The Accelerator",
    "Loch N Load": "Loch-n-Load",
    "Downrange Carpex": "Downrange - Carpex",
    "Downrange Peak City": "Downrange - Peak City",
    "Downrange Green Level": "Downrange - Green Level",
    "Downrange Other": "Downrange - Other",
    "Convergence": "#1stf-convergence",
    "Swwingers": "SWWingers",
}
NOT_IN_DATA = {"The Escalator"}          # no AO with this name in the attendance data (yet)
VERIFIED = "AO name verified against the attendance data"


def classify(col, x):
    """Return (source, rule_type, rule_params, note) for one 2026 achievement column."""
    name, cat, idx = x["name"], x["cat"], x["col"]
    n = name.strip()
    if 2 <= idx <= 26 or 28 <= idx <= 51:                       # Attend / Q by AO
        if n in ("2ndF Event",):
            return "manual", "", "", "2ndF events are not in the attendance data"
        if n in NOT_IN_DATA:
            return "manual", "", "", f"Manual for now: no AO named '{n}' in the attendance data. Switch to Auto (event; ao=<AO name>) once it appears"
        role = "attend" if idx <= 26 else "q"
        return ("auto", "event", f"ao={AO_ALIAS.get(n, n)}; role={role}", VERIFIED)
    if n.startswith("TCP Sawgrass"):
        return "manual", "", "", "Manual for now: no AO containing 'Sawgrass' in the attendance data. If it is an AO or event in the data, use: event; ao=<name>; role=attend; n=3"
    if n.startswith("Complete a 1-12 every month"):
        return "auto", "month_112", "posts=12; q=1", "A month counts when it reaches 12 posts and 1 Q"
    if n.startswith("4 Qs in one day"):
        return "auto", "n_in_day", "n=4; role=q", ""
    if n.startswith("Post on a day when the total people posting"):
        return "auto", "event", "role=any; min_day_pax=50; not_ao=#1stf-convergence", VERIFIED
    if "Waffle House" in n:
        return "auto", "event", "ao=Mojo Dojo Casa House; role=attend; max_pax=4", VERIFIED
    notes = ""
    if n == "Complete a 6 pack":
        return "auto", "week_pack", "n=6; role=any; group=sixpack", "6 workouts (post or Q) in a Mon-Sun week; counts on the last workout of the week. Pax can use Pick my 2"
    elif "6 pack of Qs" in n:
        return "auto", "week_pack", "n=6; role=q; group=sixpack", "6 Qs in a Mon-Sun week; counts on the last Q of the week. Pax can use Pick my 2. group=sixpack: each 6-pack achievement needs its own week"
    elif n.startswith("Do a six pack + EC"):
        return "manual", "", "group=sixpack", "Manual (the data has no EC marker). group=sixpack: its week can't also count for another 6-pack achievement"
    elif "8-pack" in n:
        notes = "Could be Auto once the definition of an 8-pack is confirmed"
    elif "starskys" in n:
        notes = "Could be Auto once the Starsky workouts are identified (ao=...)"
    elif n.startswith("Post at MOAB"):
        return "auto", "event", "ao=MOAB; role=any", VERIFIED
    elif "Picnic" in n or "Christmas Party" in n or "Highland Games" in n or "Tour de Lightmere" in n:
        notes = "Could be Auto: event; dates=YYYY-MM-DD (one or more dates) once 2027 dates are set"
    elif "colder than 25" in n or "raining" in n or "snow on the pavement" in n or "temperature" in n:
        notes = "Needs weather data; manual for now"
    elif "FNG" in n or "VQ" in n:
        notes = "Needs FNG/VQ flags in the data; manual for now"
    elif "this year's election" in n:
        notes = "REVIEW: 2027 has no major general election; confirm or replace"
    if "2026" in name or "2025" in name:
        notes = (notes + "; " if notes else "") + "Year updated for 2027"
    return "manual", "", "", notes


def build(seed_path, out_dir, csv_dir):
    seed = json.load(open(seed_path))
    rows = []
    for i, x in enumerate(seed["cols"], 1):
        src, rt, rp, note = classify(x["col"], x)
        name = fix_year(x["name"].strip())
        if "Year updated" in note or name != x["name"].strip():
            note = note if "Year updated" in note else (note + "; " if note else "") + "Year updated for 2027"
        rows.append({"id": f"A{i:03d}", "name": name, "tier": x["tier"], "category": x["cat"],
                     "points": x["pts"], "source": "Auto" if src == "auto" else "Manual",
                     "start_date": START, "end_date": END, "active": "TRUE",
                     "rule_type": rt, "rule_params": rp, "notes": note})
    bonuses = [
        {"id": "B1", "label": "Complete all SCary achievements", "scope": "tier", "match": "SCary", "points": 50, "first_points": 100},
        {"id": "B2", "label": "Complete all SCaryer achievements", "scope": "tier", "match": "SCaryer", "points": 75, "first_points": 150},
        {"id": "B3", "label": "Complete all SCaryest achievements", "scope": "tier", "match": "SCaryest", "points": 100, "first_points": 200},
        {"id": "B4", "label": "Complete all Beast Mode achievements", "scope": "category", "match": "Beast Mode", "points": 100, "first_points": 200},
        {"id": "B5", "label": "Complete all SCaryness achievements", "scope": "category", "match": "SCaryness", "points": 100, "first_points": 200},
    ]
    settings = [
        {"key": "title", "value": "World's SCaryest Man 2027"},
        {"key": "season_start", "value": START},
        {"key": "season_end", "value": END},
        {"key": "catalog_lock_date", "value": "2027-10-01"},
        {"key": "per_workout_cap", "value": "2"},
        {"key": "exclude_pax", "value": "F3 South Cary"},      # names that are not real people; separate several with |
    ]
    claims_cols = ["timestamp", "pax", "achievement_id", "achievement_name", "date", "ao", "evidence", "note", "status"]
    picks_cols = ["timestamp", "pax", "date", "ao", "pick1", "pick2", "pick1_name", "pick2_name"]
    over_cols = ["pax", "achievement_id", "action", "date", "note"]

    # ---------------- CSVs (used by tests and as an import fallback)
    os.makedirs(csv_dir, exist_ok=True)

    def write_csv(name, cols, data):
        with open(os.path.join(csv_dir, f"{name}.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(data)

    write_csv("Catalog", CATALOG_COLS, rows)
    write_csv("Bonuses", ["id", "label", "scope", "match", "points", "first_points"], bonuses)
    write_csv("Settings", ["key", "value"], settings)
    write_csv("Claims", claims_cols, [])
    write_csv("Picks", picks_cols, [])
    write_csv("Overrides", over_cols, [])
    adj_cols = ["pax", "achievement_name", "points", "date", "note", "added"]
    write_csv("Adjustments", adj_cols, [])

    # ---------------- workbook
    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="1F2937")
    head_font = Font(bold=True, color="FFFFFF")

    def sheet(title, cols, data, widths, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        ws.append(cols)
        for c in ws[1]:
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(vertical="center")
        for r in data:
            ws.append([r.get(c, "") for c in cols])
        for i, wd in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = wd
        ws.freeze_panes = "A2"
        return ws

    # Start here
    ws = wb.active
    ws.title = "Start here"
    text = [
        ("World's SCaryest Man 2027 - admin sheet", True),
        ("", False),
        ("This sheet is the control panel. Participants never edit it. They use the website, which writes to Claims and Picks.", False),
        ("", False),
        ("TABS", True),
        ("Catalog     - every achievement: points, start/end dates, Auto or Manual, and the rule for Auto ones. Add a row to add an achievement.", False),
        ("Claims      - achievements logged on the website (Manual ones). Nothing needs approval. To veto one, type VETO in its status column.", False),
        ("Picks       - participants' choice of which 2 achievements count when a workout qualifies for more than 2.", False),
        ("Overrides   - your tools: veto ANY achievement for a pax (including Auto), or award one by hand.", False),
        ("Bonuses     - completion bonuses (points, and the total awarded to whoever finishes first).", False),
        ("Settings    - season dates, the date bonuses switch on, the per-workout cap.", False),
        ("Rule types  - what each Auto rule_type does and what goes in rule_params.", False),
        ("", False),
        ("TO ADD AN ACHIEVEMENT", True),
        ("1. Add a row to Catalog with a new unique id (e.g. A114), name, tier, category, points, start_date and end_date (YYYY-MM-DD).", False),
        ("2. Source = Manual: pax log it on the website; it appears in their dropdown automatically.", False),
        ("3. Source = Auto: choose a rule_type and fill rule_params (see Rule types). Then run the engine's --check to see how many pax match.", False),
        ("4. Set Active to FALSE to hide an achievement. Never delete a row that has already been earned.", False),
        ("", False),
        ("SHARING: Share this sheet as 'Anyone with the link can VIEW'. The engine reads it that way. Only you should be an editor.", False),
    ]
    for t, b in text:
        ws.append([t])
        if b:
            ws.cell(ws.max_row, 1).font = Font(bold=True, size=13)
    ws.column_dimensions["A"].width = 150

    cws = sheet("Catalog", CATALOG_COLS, rows, [8, 70, 10, 16, 8, 9, 12, 12, 8, 12, 48, 60])
    dv1 = DataValidation(type="list", formula1='"Auto,Manual"', allow_blank=False)
    dv2 = DataValidation(type="list", formula1='"TRUE,FALSE"', allow_blank=True)
    dv3 = DataValidation(type="list", formula1='"' + ",".join(RULE_TYPES) + '"', allow_blank=True)
    for dv, col in ((dv1, "F"), (dv2, "I"), (dv3, "J")):
        cws.add_data_validation(dv)
        dv.add(f"{col}2:{col}1000")
    cws.auto_filter.ref = f"A1:L{len(rows) + 1}"

    cl = sheet("Claims", claims_cols, [], [20, 16, 14, 50, 12, 24, 50, 30, 10])
    dvs = DataValidation(type="list", formula1='"VETO"', allow_blank=True)
    cl.add_data_validation(dvs)
    dvs.add("I2:I5000")
    sheet("Picks", picks_cols, [], [20, 16, 12, 24, 10, 10, 40, 40])
    ov = sheet("Overrides", over_cols, [], [18, 14, 10, 12, 50])
    dva = DataValidation(type="list", formula1='"veto,award"', allow_blank=False)
    ov.add_data_validation(dva)
    dva.add("C2:C1000")
    sheet("Adjustments", adj_cols, [], [20, 40, 8, 12, 40, 20])
    sheet("Bonuses", ["id", "label", "scope", "match", "points", "first_points"], bonuses, [6, 44, 10, 16, 8, 12])
    sheet("Settings", ["key", "value"], settings, [22, 30])
    rt = wb.create_sheet("Rule types")
    rt.append(["rule_type", "what it does", "rule_params (key=value; key=value)", "example"])
    for c in rt[1]:
        c.fill, c.font = head_fill, head_font
    examples = {
        "event": "ao=Kryptonite; role=attend      |   ao_contains=Sawgrass; n=3      |   role=any; min_day_pax=50; not_ao=Convergence      |   dates=2027-04-17|2027-04-24",
        "month_112": "posts=12; q=1",
        "n_in_day": "n=4; role=q",
        "week_pack": "n=6; role=q",
        "distinct_ao": "n=3; days=7; role=any",
    }
    for k, v in RULE_TYPES.items():
        rt.append([k, v, "", examples.get(k, "")])
    rt.append([])
    rt.append(["Filter keys (event, n_in_day, week_pack)", "group = (any row, Auto or Manual) rows sharing a group name each need their own Mon-Sun week for one pax, e.g. group=sixpack | ao = one AO name | aos = several, separated by | | ao_contains = part of a name | not_ao = exclude AOs | "
               "role = attend (posted, did not Q) / q / any | min_pax, max_pax = people at that workout | "
               "min_day_pax = more than this many people posted that day (all AOs) | dates = specific dates, separated by | | "
               "weekday = Mon|Wed | n = which occurrence completes it (3 = the third qualifying workout)"])
    for col, wd in zip("ABCD", (16, 70, 40, 100)):
        rt.column_dimensions[col].width = wd
    for row in rt.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(os.path.join(out_dir, "scaryest-2027-sheet.xlsx"))
    return rows


if __name__ == "__main__":
    rows = build(sys.argv[1], sys.argv[2], sys.argv[3])
    auto = sum(1 for r in rows if r["source"] == "Auto")
    print(f"{len(rows)} achievements, {auto} Auto, {len(rows) - auto} Manual")
