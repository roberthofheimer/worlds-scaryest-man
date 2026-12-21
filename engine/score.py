#!/usr/bin/env python3
"""World's SCaryest Man scoring engine.

Reads   : attendance data (parquet/csv), plus the Google Sheet tabs
          Catalog, Claims, Picks, Overrides, Adjustments, Bonuses, Settings
Writes  : site/data/results.json   (the Results and Log pages read this)

Usage:
    python -m engine.score                       # normal run (uses env vars below)
    python -m engine.score --check               # setup check: columns, AO names, rules that match nobody
    python -m engine.score --sheet-dir tests/demo_sheet --attendance tests/demo_attendance.csv --today 2027-06-15

Env:
    SHEET_ID            Google Sheet id (sheet must be viewable by anyone with the link)
    ATTENDANCE_URL      default https://f3southcary.com/stats/data/attendance.parquet
    ATTENDANCE_FILE     optional local file instead of downloading
    COL_PAX COL_DATE COL_EVENT COL_Q COL_AO   column names in the attendance file
                        (defaults: pax, date, event_id, q, ao)
"""
import argparse
import csv
import datetime as dt
import difflib
import io
import json
import os
import sys
import tempfile
import urllib.parse
import urllib.request
from collections import defaultdict

import pandas as pd

from . import rules as R

ATTENDANCE_URL = "https://f3southcary.com/stats/data/attendance.parquet"
SHEET_TABS = ["Catalog", "Claims", "Picks", "Overrides", "Adjustments", "Bonuses", "Settings"]


# ----------------------------------------------------------------------------- small helpers
def parse_date(s):
    if isinstance(s, dt.datetime):
        return s.date()
    if isinstance(s, dt.date):
        return s
    s = str(s or "").strip()
    if not s:
        return None
    s = s.split("T")[0].split(" ")[0] if s[:4].isdigit() else s
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def truthy(s, default=True):
    s = str(s or "").strip().lower()
    if s == "":
        return default
    return s in ("true", "yes", "y", "1", "x", "checked")


def parse_params(s):
    out = {}
    for part in str(s or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out


def to_int(s, default=0):
    try:
        return int(float(str(s).replace(",", "").strip()))
    except ValueError:
        return default


def norm_cols(df):
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    return df


# ----------------------------------------------------------------------------- loading
def read_sheet_tab(name, sheet_dir=None, sheet_id=None):
    if sheet_dir:
        path = os.path.join(sheet_dir, f"{name}.csv")
        if not os.path.exists(path):
            return pd.DataFrame()
        return norm_cols(pd.read_csv(path, dtype=str, keep_default_na=False))
    url = (f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet="
           f"{urllib.parse.quote(name)}")
    req = urllib.request.Request(url, headers={"User-Agent": "scaryest-engine"})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read().decode("utf-8", errors="replace")
    if not text.strip():
        return pd.DataFrame()
    return norm_cols(pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False))


def load_attendance(path_or_url):
    cols = {
        "pax": os.environ.get("COL_PAX") or "pax",          # `or` because GitHub passes unset variables as ""
        "date": os.environ.get("COL_DATE") or "date",
        "event_id": os.environ.get("COL_EVENT") or "event_id",
        "q": os.environ.get("COL_Q") or "q",
        "ao": os.environ.get("COL_AO") or "ao",
    }
    tmp = None
    path = path_or_url
    if str(path).startswith("http"):
        tmp = tempfile.NamedTemporaryFile(suffix=os.path.splitext(path)[1] or ".parquet", delete=False)
        req = urllib.request.Request(path, headers={"User-Agent": "scaryest-engine"})
        with urllib.request.urlopen(req, timeout=120) as r:
            tmp.write(r.read())
        tmp.close()
        path = tmp.name
    if path.endswith(".csv"):
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
    else:
        try:
            import duckdb
            df = duckdb.connect().execute("select * from read_parquet(?)", [path]).df()
        except ImportError:
            df = pd.read_parquet(path)
    raw_columns = list(df.columns)
    lower = {c.lower(): c for c in df.columns}
    missing = [k for k in ("pax", "date", "event_id", "q") if cols[k].lower() not in lower]
    if missing:
        sys.exit(f"Attendance file is missing column(s) {missing}. It has: {raw_columns}. "
                 f"Set COL_PAX / COL_DATE / COL_EVENT / COL_Q (and COL_AO) to the right names.")
    out = pd.DataFrame({k: df[lower[cols[k].lower()]] for k in ("pax", "date", "event_id", "q")})
    out["ao"] = df[lower[cols["ao"].lower()]] if cols["ao"].lower() in lower else ""
    out["pax"] = out["pax"].astype(str).str.strip()
    out["ao"] = out["ao"].fillna("").astype(str).str.strip()
    out["event_id"] = out["event_id"].astype(str)
    out["date"] = out["date"].apply(parse_date)
    out["q"] = pd.to_numeric(out["q"].replace({"True": 1, "False": 0, "true": 1, "false": 0}),
                             errors="coerce").fillna(0).clip(0, 1).astype(int)
    out = out[out["date"].notna() & (out["pax"] != "")]
    out = out.drop_duplicates(["pax", "event_id"])
    out["ao_l"] = out["ao"].str.lower()
    out["n_pax"] = out.groupby("event_id")["pax"].transform("nunique")
    out["key"] = [f"{d}|{a}" if a else f"ev{e}" for d, a, e in zip(out["date"], out["ao_l"], out["event_id"])]
    has_ao = cols["ao"].lower() in lower
    return out.reset_index(drop=True), has_ao, raw_columns


# ----------------------------------------------------------------------------- catalog etc.
def retarget(d, year):
    """Move a date into another year (used to replay a past season with this year's Catalog)."""
    if d is None or year is None:
        return d
    try:
        return d.replace(year=year)
    except ValueError:                      # Feb 29
        return d.replace(year=year, day=28)


def load_settings(df, today, year=None):
    s = {}
    if len(df):
        for r in df.itertuples():
            k = str(getattr(r, "key", "")).strip().lower()
            if k:
                s[k] = str(getattr(r, "value", "")).strip()
    season_start = retarget(parse_date(s.get("season_start")), year) or dt.date(year or today.year, 1, 1)
    season_end = retarget(parse_date(s.get("season_end")), year) or dt.date(year or today.year, 12, 31)
    return {
        "title": s.get("title", "World's SCaryest Man"),
        "season_start": season_start,
        "season_end": season_end,
        "lock_date": retarget(parse_date(s.get("catalog_lock_date")), year) or dt.date(season_end.year, 10, 1),
        "cap": to_int(s.get("per_workout_cap"), 2) or 2,
        "exclude": {x.strip().lower() for x in s.get("exclude_pax", "").split("|") if x.strip()},
    }


def load_catalog(df, S, year=None):
    items = []
    for r in df.to_dict("records") if len(df) else []:
        cid = str(r.get("id", "")).strip()
        if not cid or not str(r.get("name", "")).strip():
            continue
        items.append({
            "id": cid,
            "name": str(r["name"]).strip(),
            "tier": str(r.get("tier", "")).strip(),
            "category": str(r.get("category", "")).strip(),
            "points": to_int(r.get("points")),
            "source": "auto" if str(r.get("source", "")).strip().lower() == "auto" else "manual",
            "start": retarget(parse_date(r.get("start_date")), year) or S["season_start"],
            "end": retarget(parse_date(r.get("end_date")), year) or S["season_end"],
            "active": truthy(r.get("active"), True),
            "rule_type": str(r.get("rule_type", "")).strip().lower(),
            "params": parse_params(r.get("rule_params")),
        })
    return items


def canon_factory(att):
    names = {n.lower(): n for n in att["pax"].unique()}
    return lambda s: names.get(str(s).strip().lower(), str(s).strip())


# ----------------------------------------------------------------------------- allocation
def allocate(occs, points, pins, cap):
    """occs: {ach: [occ,...]} each occ = dict(date,key,src,...)
    pins: {key: [ach, ach]} chosen by the pax. Returns (placed {ach: occ}, capped [ach])."""
    placed, slot, pinned = {}, defaultdict(list), defaultdict(int)
    for key, achs in pins.items():
        for a in achs[:cap]:
            if a in placed:
                continue
            for o in occs.get(a, []):
                if o["key"] == key and o["src"] != "override":
                    placed[a] = o
                    pinned[key] += 1
                    break
    for a, lst in occs.items():            # commissioner awards bypass the cap
        for o in lst:
            if o["src"] == "override":
                placed[a] = o
                break
    todo = [a for a in occs if a not in placed]
    todo.sort(key=lambda a: (-points[a], min(o["date"] for o in occs[a])))

    def attempt(a, seen):
        for o in sorted(occs[a], key=lambda o: o["date"]):
            k = o["key"]
            if k in seen:
                continue
            seen.add(k)
            if cap - pinned[k] - len(slot[k]) > 0:
                slot[k].append(a)
                placed[a] = o
                return True
            for b in list(slot[k]):
                if attempt(b, seen):
                    slot[k].remove(b)
                    slot[k].append(a)
                    placed[a] = o
                    return True
        return False

    capped = []
    for a in todo:
        if not attempt(a, set()):
            capped.append(a)
    return placed, capped


def week_of(d):
    return (d - dt.timedelta(days=d.weekday())).isoformat()


def separate_weeks(by_ach, cat, points):
    """Achievements that share `group=NAME` in their rule_params must each use a DIFFERENT Monday-Sunday
    week for one pax ("completed separately"). It is a best-points matching of achievements to weeks.
    Commissioner awards are never held to it. Returns (by_ach, ids that found no week of their own)."""
    groups = defaultdict(list)
    for a in by_ach:
        g = str(cat[a]["params"].get("group", "")).strip().lower()
        if g:
            groups[g].append(a)
    dropped = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        wocc = {a: [{"date": o["date"], "key": week_of(o["date"]), "src": "auto"} for o in by_ach[a] if o["src"] != "override"]
                for a in members}
        wocc = {a: v for a, v in wocc.items() if v}
        placed, _ = allocate(wocc, points, {}, 1)
        for a in wocc:
            if a not in placed:
                dropped.add(a)
                by_ach[a] = [o for o in by_ach[a] if o["src"] == "override"]
            else:
                wk = placed[a]["key"]
                by_ach[a] = [o for o in by_ach[a] if o["src"] == "override" or week_of(o["date"]) == wk]
    return {a: v for a, v in by_ach.items() if v}, dropped


# ----------------------------------------------------------------------------- main compute
def compute(att, has_ao, tabs, today, verbose=False, season_year=None):
    S = load_settings(tabs["Settings"], today, season_year)
    catalog = [c for c in load_catalog(tabs["Catalog"], S, season_year) if c["active"]]
    cat = {c["id"]: c for c in catalog}
    warnings = []
    if S["exclude"]:                                   # Settings > exclude_pax: not real people (e.g. a group account)
        att = att[~att["pax"].str.strip().str.lower().isin(S["exclude"])]
    canon = canon_factory(att)

    # workout keys per (pax, date)
    keys_on = defaultdict(set)
    for r in att.itertuples():
        keys_on[(r.pax, r.date)].add(r.key)

    def manual_key(pax, d, ao):
        ao = str(ao or "").strip().lower()
        if ao:
            return f"{d}|{ao}"
        ks = keys_on.get((pax, d), set())
        return next(iter(ks)) if len(ks) == 1 else f"{d}|?"

    # ---- automatic occurrences
    occs = defaultdict(lambda: defaultdict(list))        # pax -> ach -> [occ]
    auto_counts = {}
    for c in catalog:
        if c["source"] != "auto":
            continue
        if not c["rule_type"]:
            warnings.append(f"{c['id']} '{c['name']}' is Auto but has no rule_type")
            continue
        window = att[(att["date"] >= c["start"]) & (att["date"] <= c["end"])]
        try:
            found = R.run_rule(c["rule_type"], c["params"], window, c["start"], c["end"])
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{c['id']} '{c['name']}': rule failed ({e})")
            found = []
        auto_counts[c["id"]] = len({p for p, _, _ in found})
        for pax, d, key in found:
            occs[pax][c["id"]].append({"date": d, "key": key, "src": "auto"})

    # ---- claims, overrides, picks
    claim_log = defaultdict(list)
    for i, r in enumerate(tabs["Claims"].to_dict("records") if len(tabs["Claims"]) else []):
        pax = canon(r.get("pax", ""))
        aid = str(r.get("achievement_id", "")).strip()
        d = parse_date(r.get("date"))
        if pax.lower() in S["exclude"]:
            continue
        if not pax or not aid:
            continue
        entry = {"id": aid, "date": d.isoformat() if d else "", "evidence": r.get("evidence", ""),
                 "name": cat[aid]["name"] if aid in cat else aid, "row": i + 2}
        if str(r.get("status", "")).strip().lower() in ("veto", "vetoed", "reject", "rejected"):
            entry["status"] = "vetoed"
        elif aid not in cat:
            entry["status"] = "unknown achievement"
        elif cat[aid]["source"] == "auto":
            entry["status"] = "auto achievement (nothing to log)"
        elif not d:
            entry["status"] = "bad date"
        elif not (cat[aid]["start"] <= d <= cat[aid]["end"]):
            entry["status"] = f"outside {cat[aid]['start']:%b %-d}-{cat[aid]['end']:%b %-d}"
        else:
            entry["status"] = "pending"
            occs[pax][aid].append({"date": d, "key": manual_key(pax, d, r.get("ao")), "src": "manual", "row": i})
            entry["_occ"] = occs[pax][aid][-1]
        claim_log[pax].append(entry)

    vetoed = defaultdict(set)
    for r in tabs["Overrides"].to_dict("records") if len(tabs["Overrides"]) else []:
        pax, aid, act = canon(r.get("pax", "")), str(r.get("achievement_id", "")).strip(), str(r.get("action", "")).strip().lower()
        if not pax or aid not in cat:
            continue
        if act == "veto":
            vetoed[pax].add(aid)
        elif act == "award":
            d = parse_date(r.get("date")) or today
            occs[pax][aid].append({"date": d, "key": f"override|{pax}|{aid}", "src": "override"})

    pins = defaultdict(dict)                                     # pax -> key -> [a1, a2]
    for r in tabs["Picks"].to_dict("records") if len(tabs["Picks"]) else []:
        pax, d = canon(r.get("pax", "")), parse_date(r.get("date"))
        if not pax or not d:
            continue
        picks = [str(r.get(k, "")).strip() for k in ("pick1", "pick2")]
        picks = [p for p in picks if p]
        pins[pax][manual_key(pax, d, r.get("ao"))] = picks      # later rows replace earlier

    # ---- allocate per pax
    points = {c["id"]: c["points"] for c in catalog}
    people = {}
    for pax, by_ach in occs.items():
        by_ach = {a: [o for o in lst if cat[a]["start"] <= o["date"] <= cat[a]["end"]]
                  for a, lst in by_ach.items() if a in cat and a not in vetoed[pax]}
        by_ach = {a: lst for a, lst in by_ach.items() if lst}
        by_ach, dropped = separate_weeks(by_ach, cat, points)
        placed, capped = allocate(by_ach, points, pins.get(pax, {}), S["cap"])
        people[pax] = {"occs": by_ach, "placed": placed, "capped": set(capped)}
        for e in claim_log.get(pax, []):
            if e["id"] in dropped and e["id"] in cat and e["status"] == "pending":
                e["status"] = "needs its own week (another " + cat[e["id"]]["params"].get("group", "grouped") + " achievement already uses it)"
        for e in claim_log.get(pax, []):
            o = e.pop("_occ", None)
            if o is None:
                continue
            a = e["id"]
            if a in vetoed[pax]:
                e["status"] = "vetoed"
            elif placed.get(a) is o:
                e["status"] = "counted"
            elif a in placed:
                e["status"] = "already counted"
            elif a in capped:
                e["status"] = "over the 2-per-workout limit"
        # veto'd-by-override claims
    for pax, ents in claim_log.items():
        for e in ents:
            e.pop("_occ", None)
            if e["id"] in vetoed[pax] and e["status"] in ("pending",):
                e["status"] = "vetoed"

    # ---- adjustments (penalties, or extra points): pax, achievement_name, points (+/-), date, note
    adjust = defaultdict(list)
    adj_df = tabs.get("Adjustments")
    if adj_df is not None and len(adj_df):
        if not {"pax", "points"} <= set(adj_df.columns):
            warnings.append("Adjustments tab needs the columns pax, achievement_name, points, date (ignored)")
        else:
            known = {n.lower(): n for n in att["pax"].unique()}
            for i, r in enumerate(adj_df.to_dict("records")):
                raw = str(r.get("pax", "")).strip()
                if not raw:
                    continue
                pax = canon(raw)
                if pax.lower() in S["exclude"]:
                    continue
                try:
                    pts = int(float(str(r.get("points", "")).replace(",", "").replace("+", "").strip()))
                except ValueError:
                    warnings.append(f"Adjustments row {i + 2}: points '{r.get('points')}' is not a number (skipped)")
                    continue
                if pax.lower() not in known:
                    close = difflib.get_close_matches(pax, list(known.values()), n=1)
                    warnings.append(f"Adjustments row {i + 2}: '{raw}' is not in the attendance data" + (f" (did you mean '{close[0]}'?)" if close else ""))
                d = parse_date(r.get("date")) or today
                label = str(r.get("achievement_name", "") or r.get("name", "") or r.get("label", "")).strip() or "Adjustment"
                adjust[pax].append({"name": label, "points": pts, "date": d.isoformat()})
                people.setdefault(pax, {"occs": {}, "placed": {}, "capped": set()})

    # ---- bonuses
    bonus_defs = []
    for r in tabs["Bonuses"].to_dict("records") if len(tabs["Bonuses"]) else []:
        bid = str(r.get("id", "")).strip()
        if not bid:
            continue
        scope, match = str(r.get("scope", "")).strip().lower(), str(r.get("match", "")).strip().lower()
        members = [c["id"] for c in catalog
                   if (scope == "tier" and c["tier"].lower() == match)
                   or (scope == "category" and c["category"].lower() == match)
                   or (scope == "all")]
        bonus_defs.append({"id": bid, "label": str(r.get("label", bid)), "points": to_int(r.get("points")),
                           "first_points": to_int(r.get("first_points")) or to_int(r.get("points")),
                           "members": members})
    bonuses_live = today >= S["lock_date"]
    completion = {}
    for b in bonus_defs:
        comp = {}
        for pax, pd_ in people.items():
            if b["members"] and all(m in pd_["placed"] for m in b["members"]):
                comp[pax] = max(pd_["placed"][m]["date"] for m in b["members"])
        b["completed"] = comp
        b["first_date"] = min(comp.values()) if comp else None
        completion[b["id"]] = comp

    # ---- assemble results
    results = []
    for pax, pd_ in people.items():
        placed = pd_["placed"]
        base = sum(points[a] for a in placed)
        bonus_pts, bonus_rows = 0, []
        for b in bonus_defs:
            done = sum(1 for m in b["members"] if m in placed)
            earned = 0
            if bonuses_live and pax in b["completed"]:
                first = b["completed"][pax] == b["first_date"]
                earned = b["first_points"] if first else b["points"]
            bonus_pts += earned
            bonus_rows.append({"id": b["id"], "label": b["label"], "done": done, "total": len(b["members"]),
                               "points": b["points"], "first_points": b["first_points"], "earned": earned})
        adj_rows = sorted(adjust.get(pax, []), key=lambda x: x["date"])
        adj_pts = sum(a["points"] for a in adj_rows)
        total = base + bonus_pts + adj_pts
        if base + bonus_pts <= 0 and not adj_rows:
            continue
        completed = [{"id": a, "name": cat[a]["name"], "tier": cat[a]["tier"], "category": cat[a]["category"],
                      "points": cat[a]["points"], "date": o["date"].isoformat(), "source": o["src"]}
                     for a, o in sorted(placed.items(), key=lambda kv: kv[1]["date"])]
        incomplete = []
        for c in catalog:
            if c["id"] in placed:
                continue
            if c["id"] in vetoed[pax]:
                status = "vetoed"
            elif c["id"] in pd_["capped"]:
                status = "capped"
            elif today < c["start"]:
                status = "upcoming"
            elif today > c["end"]:
                status = "ended"
            else:
                status = "open"
            incomplete.append({"id": c["id"], "name": c["name"], "tier": c["tier"], "category": c["category"],
                               "points": c["points"], "source": c["source"], "status": status,
                               "start": c["start"].isoformat(), "end": c["end"].isoformat()})
        # crowded workouts: more than `cap` candidate achievements at one workout
        by_key = defaultdict(list)
        for a, lst in pd_["occs"].items():
            for o in lst:
                if o["src"] != "override":
                    by_key[o["key"]].append((a, o))
        crowded = []
        for key, lst in by_key.items():
            if len(lst) <= S["cap"]:
                continue
            d = lst[0][1]["date"]
            crowded.append({
                "key": key, "date": d.isoformat(),
                "ao": key.split("|")[1] if "|" in key and key.split("|")[1] not in ("?", "") else "",
                "candidates": sorted([{
                    "id": a, "name": cat[a]["name"], "points": cat[a]["points"],
                    "counted": placed.get(a) is o,
                    "elsewhere": any(x["key"] != key for x in pd_["occs"][a]),
                    "counted_elsewhere": a in placed and placed[a] is not o,
                } for a, o in lst], key=lambda x: -x["points"]),
            })
        crowded.sort(key=lambda x: x["date"], reverse=True)
        results.append({"name": pax, "points": total, "base_points": base, "bonus_points": bonus_pts,
                        "adjustment_points": adj_pts, "adjustments": adj_rows,
                        "completed": completed, "incomplete": incomplete, "bonuses": bonus_rows,
                        "crowded": crowded, "claims": claim_log.get(pax, [])})

    results.sort(key=lambda r: (-r["points"], r["name"].lower()))
    rank, last = 0, None
    for i, r in enumerate(results, 1):
        if r["points"] != last:
            rank, last = i, r["points"]
        r["rank"] = rank
    for ents in claim_log.values():
        pass

    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "title": S["title"] + (f" (replay of {season_year})" if season_year else ""),
        "replay_year": season_year,
        "season": {"start": S["season_start"].isoformat(), "end": S["season_end"].isoformat()},
        "cap": S["cap"],
        "bonuses_live": bonuses_live,
        "bonuses_start": S["lock_date"].isoformat(),
        "catalog": [{"id": c["id"], "name": c["name"], "tier": c["tier"], "category": c["category"],
                     "points": c["points"], "source": c["source"],
                     "start": c["start"].isoformat(), "end": c["end"].isoformat()} for c in catalog],
        "bonus_defs": [{"id": b["id"], "label": b["label"], "points": b["points"],
                        "first_points": b["first_points"], "size": len(b["members"])} for b in bonus_defs],
        "aos": sorted(a for a in att["ao"].unique() if a),
        "form_pax": sorted(set(att["pax"]) | {p for p in people}, key=str.lower),
        "pax": results,
        "warnings": warnings,
    }
    return out, auto_counts


# ----------------------------------------------------------------------------- check mode
def run_check(att, has_ao, raw_cols, tabs, today, season_year=None):
    S = load_settings(tabs["Settings"], today, season_year)
    catalog = [c for c in load_catalog(tabs["Catalog"], S, season_year) if c["active"]]
    print("Attendance columns found:", raw_cols)
    print(f"Rows: {len(att):,}   PAX: {att['pax'].nunique()}   dates: {att['date'].min()} .. {att['date'].max()}")
    if not has_ao:
        print("!! No AO column found. Rules that use ao/aos will match nobody. Set COL_AO to its name.")
    aos = sorted(a for a in att["ao"].unique() if a)
    print(f"\nAO names in the data ({len(aos)}):\n  " + "\n  ".join(aos))
    out, counts = compute(att, has_ao, tabs, today, season_year=season_year)
    print(f"\nSeason window: {S['season_start']} .. {S['season_end']}" + (f"  (REPLAY of {season_year})" if season_year else ""))
    print("Automatic achievements and how many pax currently qualify:")
    zero = []
    for c in catalog:
        if c["source"] != "auto":
            continue
        n = counts.get(c["id"], 0)
        print(f"  {c['id']:6} {n:3}  {c['name']}")
        if n == 0:
            zero.append(c)
    if zero:
        print("\nAuto rules matching NOBODY (typo in an AO name, a window with no data yet, or a rule that needs fixing):")
        for c in zero:
            hint = ""
            for k in ("ao", "aos", "ao_contains"):
                if k in c["params"]:
                    for nm in R._split(c["params"][k]):
                        close = difflib.get_close_matches(nm, [a.lower() for a in aos], n=2, cutoff=0.5)
                        hint += f"   '{nm}' -> did you mean {close}?" if close else f"   '{nm}' not found"
            print(f"  {c['id']} {c['name']} [{c['rule_type']}; {c['params']}]{hint}")
    for w in out["warnings"]:
        print("WARNING:", w)


# ----------------------------------------------------------------------------- cli
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--sheet-dir")
    ap.add_argument("--attendance")
    ap.add_argument("--today")
    ap.add_argument("--season-year", type=int, help="Replay: score this past year using the Catalog's rules, e.g. 2026")
    ap.add_argument("--out", default="site/data/results.json")
    a = ap.parse_args()
    today = parse_date(a.today) or dt.datetime.now(dt.timezone(dt.timedelta(hours=-5))).date()
    sheet_id = os.environ.get("SHEET_ID")
    if not a.sheet_dir and not sheet_id:
        sys.exit("Set SHEET_ID (or pass --sheet-dir).")
    src = a.attendance or os.environ.get("ATTENDANCE_FILE") or os.environ.get("ATTENDANCE_URL") or ATTENDANCE_URL
    att, has_ao, raw_cols = load_attendance(src)
    tabs = {}
    for t in SHEET_TABS:
        try:
            tabs[t] = read_sheet_tab(t, a.sheet_dir, sheet_id)
        except Exception as exc:  # noqa: BLE001
            if t == "Catalog":
                sys.exit(f"Could not read the Catalog tab ({exc}). Is the sheet shared as 'Anyone with the link: Viewer'? Is SHEET_ID right?")
            print(f"NOTE: tab '{t}' could not be read ({exc}); treating it as empty.")
            tabs[t] = pd.DataFrame()
    if not len(tabs["Catalog"]):
        sys.exit("The Catalog tab is empty.")
    season_year = a.season_year or to_int(os.environ.get("SEASON_YEAR"), 0) or None
    if season_year and not a.today and season_year < today.year:
        today = dt.date(season_year, 12, 31)          # a finished season is scored as of its last day
    if a.check:
        run_check(att, has_ao, raw_cols, tabs, today, season_year)
        return
    out, _ = compute(att, has_ao, tabs, today, season_year=season_year)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    print(f"Wrote {a.out}: {len(out['pax'])} pax with points, {len(out['catalog'])} achievements, "
          f"{len(out['warnings'])} warnings")
    for w in out["warnings"]:
        print("WARNING:", w)


if __name__ == "__main__":
    main()
