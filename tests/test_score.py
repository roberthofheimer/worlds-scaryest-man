"""Run:  python3 -I tests/test_score.py     (or: python -m unittest tests.test_score)"""
import datetime as dt
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from engine import score as S  # noqa: E402

D = dt.date


def att_frame(rows):
    """rows: (pax, 'YYYY-MM-DD', event_id, ao, q)"""
    df = pd.DataFrame(rows, columns=["pax", "date", "event_id", "ao", "q"])
    df["date"] = df["date"].apply(lambda s: dt.date.fromisoformat(s))
    df["event_id"] = df["event_id"].astype(str)
    df["ao_l"] = df["ao"].str.lower()
    df["n_pax"] = df.groupby("event_id")["pax"].transform("nunique")
    df["key"] = df.apply(lambda r: f"{r['date']}|{r['ao_l']}", axis=1)
    return df


def tab(cols, rows):
    return pd.DataFrame(rows, columns=cols, dtype=str) if rows else pd.DataFrame(columns=cols, dtype=str)


CAT_COLS = ["id", "name", "tier", "category", "points", "source", "start_date", "end_date", "active", "rule_type", "rule_params", "notes"]


def cat(*items):
    rows = []
    for i in items:
        i = dict(i)
        rows.append([i["id"], i.get("name", i["id"]), i.get("tier", "SCary"), i.get("category", "Attend"), str(i["points"]),
                     i.get("source", "Auto"), i.get("start", "2027-01-01"), i.get("end", "2027-12-31"), "TRUE",
                     i.get("rule_type", ""), i.get("rule_params", ""), ""])
    return tab(CAT_COLS, rows)


def tabs(catalog, claims=None, picks=None, overrides=None, bonuses=None, settings=None):
    return {
        "Catalog": catalog,
        "Claims": tab(["timestamp", "pax", "achievement_id", "date", "ao", "evidence", "note", "status"], claims or []),
        "Picks": tab(["timestamp", "pax", "date", "ao", "pick1", "pick2"], picks or []),
        "Overrides": tab(["pax", "achievement_id", "action", "date", "note"], overrides or []),
        "Bonuses": tab(["id", "label", "scope", "match", "points", "first_points"], bonuses or []),
        "Settings": tab(["key", "value"], settings or []),
    }


def run(att, t, today="2027-06-15"):
    out, counts = S.compute(att, True, t, dt.date.fromisoformat(today))
    return {p["name"]: p for p in out["pax"]}, out


# ------------------------------------------------------------------ scenario: crowded workout
MDCH = "Mojo Dojo Casa House"
ATT = att_frame([
    ("Alpha", "2027-03-03", "e1", MDCH, 0), ("Bob", "2027-03-03", "e1", MDCH, 1), ("Cat", "2027-03-03", "e1", MDCH, 0),
    ("Dan", "2027-03-03", "e2", "Other", 1), ("Eve", "2027-03-03", "e2", "Other", 0), ("Fay", "2027-03-03", "e2", "Other", 0),
    ("Gus", "2027-03-03", "e2", "Other", 0), ("Hal", "2027-03-03", "e2", "Other", 0),
    ("Alpha", "2027-03-10", "e3", MDCH, 0), ("Bob", "2027-03-10", "e3", MDCH, 1), ("Cat", "2027-03-10", "e3", MDCH, 0),
    ("Dan", "2027-03-10", "e3", MDCH, 0),
])
CAT = cat(
    dict(id="T1", points=5, rule_type="event", rule_params=f"ao={MDCH}; role=attend"),
    dict(id="T2", points=15, rule_type="event", rule_params=f"ao={MDCH}; role=attend; max_pax=4"),
    dict(id="T3", points=40, rule_type="event", rule_params="role=any; min_day_pax=5; not_ao=Convergence", end="2027-03-05"),
    dict(id="T4", points=75, source="Manual"),
    dict(id="T5", points=15, source="Manual"),
    dict(id="T6", points=10, rule_type="event", rule_params=f"ao={MDCH}; role=q"),
)
CLAIMS = [["2027-03-04", "Alpha", "T4", "2027-03-03", MDCH, "", "", ""],
          ["2027-03-04", "Alpha", "T5", "2027-03-03", MDCH, "", "", ""]]


def placed(p):
    return {c["id"]: c["date"] for c in p["completed"]}


class Scoring(unittest.TestCase):
    def test_default_allocation_is_best_points(self):
        res, _ = run(ATT, tabs(CAT, CLAIMS))
        a = res["Alpha"]
        self.assertEqual(placed(a), {"T4": "2027-03-03", "T3": "2027-03-03", "T2": "2027-03-10", "T1": "2027-03-10"})
        self.assertEqual(a["points"], 75 + 40 + 15 + 5)
        capped = [i["id"] for i in a["incomplete"] if i["status"] == "capped"]
        self.assertEqual(capped, ["T5"])
        st = {c["id"]: c["status"] for c in a["claims"]}
        self.assertEqual(st["T4"], "counted")
        self.assertTrue(st["T5"].startswith("over the 2-per-workout"))

    def test_crowded_report(self):
        res, _ = run(ATT, tabs(CAT, CLAIMS))
        cr = res["Alpha"]["crowded"]
        self.assertEqual(len(cr), 1)
        self.assertEqual(cr[0]["date"], "2027-03-03")
        self.assertEqual([c["id"] for c in cr[0]["candidates"]][:2], ["T4", "T3"])
        self.assertEqual(len(cr[0]["candidates"]), 5)

    def test_pax_pick_overrides_default(self):
        picks = [["2027-03-05", "Alpha", "2027-03-03", MDCH, "T2", "T5"]]
        res, _ = run(ATT, tabs(CAT, CLAIMS, picks=picks))
        a = res["Alpha"]
        self.assertEqual(placed(a), {"T2": "2027-03-03", "T5": "2027-03-03", "T1": "2027-03-10"})
        self.assertEqual(a["points"], 35)

    def test_latest_pick_wins(self):
        picks = [["2027-03-05", "Alpha", "2027-03-03", MDCH, "T2", "T5"],
                 ["2027-03-06", "Alpha", "2027-03-03", MDCH, "T4", "T3"]]
        res, _ = run(ATT, tabs(CAT, CLAIMS, picks=picks))
        self.assertEqual(res["Alpha"]["points"], 135)

    def test_veto_manual_claim_row(self):
        claims = [CLAIMS[0][:7] + ["VETO"], CLAIMS[1]]
        res, _ = run(ATT, tabs(CAT, claims))
        a = res["Alpha"]
        self.assertNotIn("T4", placed(a))
        self.assertEqual(a["points"], 40 + 15 + 15 + 5)   # T3 + T5 at 3/3, T2 moves to 3/10 (augmenting path), T1 3/10
        self.assertEqual({c["id"]: c["status"] for c in a["claims"]}["T4"], "vetoed")

    def test_veto_auto_achievement_via_overrides(self):
        res, _ = run(ATT, tabs(CAT, CLAIMS, overrides=[["Alpha", "T3", "veto", "", "disputed"]]))
        a = res["Alpha"]
        self.assertNotIn("T3", placed(a))
        self.assertEqual([i["status"] for i in a["incomplete"] if i["id"] == "T3"], ["vetoed"])

    def test_award_override_bypasses_cap(self):
        res, _ = run(ATT, tabs(CAT, CLAIMS, overrides=[["Alpha", "T6", "award", "2027-03-03", "covered a Q"]]))
        a = res["Alpha"]
        self.assertEqual(placed(a)["T6"], "2027-03-03")
        self.assertEqual(a["points"], 135 + 10)

    def test_claim_outside_window_or_for_auto_item_is_rejected_with_a_reason(self):
        cl = [["x", "Alpha", "T3", "2027-03-03", "", "", "", ""],       # T3 is Auto: nothing to log
              ["x", "Cat", "T4", "2028-01-02", "", "", "", ""],         # outside the season
              ["x", "Cat", "ZZZ", "2027-03-03", "", "", "", ""]]        # unknown id
        res, out = run(ATT, tabs(CAT, cl))
        alpha = {c["id"]: c["status"] for c in res["Alpha"]["claims"]}
        cat_ = {c["id"]: c["status"] for c in res["Cat"]["claims"]}
        self.assertTrue(alpha["T3"].startswith("auto achievement"))
        self.assertTrue(cat_["T4"].startswith("outside"))
        self.assertEqual(cat_["ZZZ"], "unknown achievement")
        self.assertNotIn("T4", placed(res["Cat"]))                      # rejected claims score nothing
        self.assertEqual(res["Cat"]["base_points"], sum(c["points"] for c in res["Cat"]["completed"]))

    def test_ao_less_manual_claim_attaches_to_the_single_workout_that_day(self):
        cl = [["x", "Alpha", "T4", "2027-03-03", "", "", "", ""], ["x", "Alpha", "T5", "2027-03-03", "", "", "", ""]]
        res, _ = run(ATT, tabs(CAT, cl))
        self.assertEqual(res["Alpha"]["points"], 135)

    def test_pax_name_matches_case_insensitively(self):
        cl = [["x", "alpha ", "T4", "2027-03-03", MDCH, "", "", ""]]
        res, _ = run(ATT, tabs(CAT, cl))
        self.assertIn("T4", placed(res["Alpha"]))


class Bonuses(unittest.TestCase):
    def setUp(self):
        self.cat = cat(dict(id="M1", points=10, source="Manual"), dict(id="M2", points=10, source="Manual"))
        self.att = att_frame([("X", "2027-01-05", "e1", "A", 0)])
        self.bon = [["B1", "All SCary", "tier", "SCary", "50", "100"]]

    def test_first_bonus_shared_on_tie_and_others_get_base(self):
        rows = []
        for who, d1, d2 in (("X", "2027-03-01", "2027-03-02"), ("Y", "2027-03-01", "2027-03-02"), ("Z", "2027-04-01", "2027-04-02")):
            rows += [["x", who, "M1", d1, "AO1", "", "", ""], ["x", who, "M2", d2, "AO2", "", "", ""]]
        res, out = run(self.att, tabs(self.cat, rows, bonuses=self.bon), today="2027-10-05")
        self.assertEqual((res["X"]["bonus_points"], res["Y"]["bonus_points"], res["Z"]["bonus_points"]), (100, 100, 50))
        self.assertEqual(res["Z"]["points"], 70)

    def test_bonuses_wait_for_the_lock_date(self):
        rows = [["x", "X", "M1", "2027-03-01", "AO1", "", "", ""], ["x", "X", "M2", "2027-03-02", "AO2", "", "", ""]]
        res, out = run(self.att, tabs(self.cat, rows, bonuses=self.bon), today="2027-06-01")
        self.assertEqual(res["X"]["bonus_points"], 0)
        self.assertFalse(out["bonuses_live"])
        self.assertEqual(res["X"]["bonuses"][0]["done"], 2)


class RuleTypes(unittest.TestCase):
    def test_month_112(self):
        rows = []
        for m in range(1, 13):
            for i in range(13):
                rows.append(("Grinder", f"2027-{m:02d}-{i + 1:02d}", f"g{m}-{i}", "A", 1 if i == 3 else 0))
        for m in range(1, 12):                                   # Slacker misses December
            for i in range(13):
                rows.append(("Slacker", f"2027-{m:02d}-{i + 1:02d}", f"s{m}-{i}", "A", 1 if i == 3 else 0))
        att = att_frame(rows)
        c = cat(dict(id="R1", points=150, rule_type="month_112", rule_params="posts=12; q=1"))
        res, _ = run(att, tabs(c), today="2027-12-30")
        self.assertIn("Grinder", res)
        self.assertEqual(res["Grinder"]["completed"][0]["date"], "2027-12-12")
        self.assertNotIn("Slacker", res)

    def test_month_112_needs_the_q(self):
        rows = [("P", f"2027-{m:02d}-{i + 1:02d}", f"p{m}-{i}", "A", 0) for m in range(1, 13) for i in range(13)]
        c = cat(dict(id="R1", points=150, rule_type="month_112", rule_params="posts=12; q=1"))
        res, _ = run(att_frame(rows), tabs(c), today="2027-12-30")
        self.assertNotIn("P", res)

    def test_n_in_day(self):
        rows = [("Q4", "2027-02-02", f"q{i}", f"AO{i}", 1) for i in range(4)] + \
               [("Q3", "2027-02-02", f"r{i}", f"AO{i}", 1) for i in range(3)]
        c = cat(dict(id="R1", points=50, rule_type="n_in_day", rule_params="n=4; role=q"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertEqual(list(res), ["Q4"])

    def test_week_pack_monday_to_sunday(self):
        days = ["2027-03-01", "2027-03-02", "2027-03-03", "2027-03-04", "2027-03-05", "2027-03-06"]   # Mon..Sat
        rows = [("W", d, f"w{d}", "A", 0) for d in days]
        rows += [("V", d, f"v{d}", "A", 0) for d in days[2:]] + [("V", "2027-03-08", "v9", "A", 0)]  # spans two weeks
        c = cat(dict(id="R1", points=35, rule_type="week_pack", rule_params="n=6"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertEqual(list(res), ["W"])
        self.assertEqual(res["W"]["completed"][0]["date"], "2027-03-06")

    def test_week_pack_counts_every_workout_and_lands_on_the_last_one(self):
        # 5 days, but Tuesday has two workouts -> 6 workouts in the week
        rows = [("T", "2027-03-01", "t1", "A", 0), ("T", "2027-03-02", "t2", "A", 0), ("T", "2027-03-02", "t3", "B", 0),
                ("T", "2027-03-04", "t4", "A", 0), ("T", "2027-03-05", "t5", "A", 0), ("T", "2027-03-07", "t6", "A", 0),
                ("S", "2027-03-01", "s1", "A", 0), ("S", "2027-03-02", "s2", "A", 0), ("S", "2027-03-03", "s3", "A", 0),
                ("S", "2027-03-04", "s4", "A", 0), ("S", "2027-03-05", "s5", "A", 0)]          # only 5 workouts
        c = cat(dict(id="R1", points=35, rule_type="week_pack", rule_params="n=6"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertEqual(list(res), ["T"])
        self.assertEqual(res["T"]["completed"][0]["date"], "2027-03-07")     # last workout of the week, not the 6th

    def test_week_pack_of_qs_only_counts_qs(self):
        rows = [("Q", f"2027-03-0{d}", f"q{d}", "A", 1) for d in range(1, 6)] + [("Q", "2027-03-06", "q6", "A", 0)]
        c = cat(dict(id="R1", points=50, rule_type="week_pack", rule_params="n=6; role=q"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertNotIn("Q", res)

    def _six_pack_cat(self):
        return cat(dict(id="P6", points=35, rule_type="week_pack", rule_params="n=6; role=any; group=sixpack"),
                   dict(id="P6Q", points=50, rule_type="week_pack", rule_params="n=6; role=q; group=sixpack"),
                   dict(id="P6EC", points=40, source="Manual", rule_params="group=sixpack"))

    def test_grouped_six_packs_need_separate_weeks(self):
        wk1 = [("X", f"2027-03-0{d}", f"x{d}", "A", 1) for d in range(1, 7)]      # one week, six Qs
        res, _ = run(att_frame(wk1), tabs(self._six_pack_cat()))
        self.assertEqual(placed(res["X"]), {"P6Q": "2027-03-06"})                  # the higher-point one wins the week
        wk2 = [("Y", f"2027-03-0{d}", f"y{d}", "A", 1) for d in range(1, 7)] + \
              [("Y", f"2027-03-{d:02d}", f"z{d}", "A", 0) for d in range(8, 14)]       # a second week with six posts
        res, _ = run(att_frame(wk2), tabs(self._six_pack_cat()))
        self.assertEqual(placed(res["Y"]), {"P6Q": "2027-03-06", "P6": "2027-03-13"})
        self.assertEqual(res["Y"]["points"], 85)

    def test_matching_gives_the_q_week_to_the_q_pack(self):
        # week 1 has 6 Qs (qualifies for both), week 2 has 6 posts without a Q (only the any-pack)
        rows = [("M", f"2027-03-0{d}", f"m{d}", "A", 1) for d in range(1, 7)] + \
               [("M", f"2027-03-{d:02d}", f"n{d}", "A", 0) for d in range(8, 14)]
        res, _ = run(att_frame(rows), tabs(self._six_pack_cat()))
        self.assertEqual(set(placed(res["M"])), {"P6Q", "P6"})

    def test_manual_claim_in_the_group_uses_up_its_week(self):
        wk1 = [("X", f"2027-03-0{d}", f"x{d}", "A", 1) for d in range(1, 7)]
        claims = [["t", "X", "P6EC", "2027-03-05", "A", "link", "", ""]]
        res, _ = run(att_frame(wk1), tabs(self._six_pack_cat(), claims))
        self.assertEqual(set(placed(res["X"])), {"P6Q"})                           # 50 beats 40 for that week
        st = {c["id"]: c["status"] for c in res["X"]["claims"]}
        self.assertTrue(st["P6EC"].startswith("needs its own week"))

    def test_distinct_ao_window(self):
        rows = [("D", "2027-05-03", "a", "AO1", 0), ("D", "2027-05-05", "b", "AO2", 0), ("D", "2027-05-07", "c", "AO3", 0),
                ("E", "2027-05-03", "d", "AO1", 0), ("E", "2027-05-12", "e", "AO2", 0), ("E", "2027-05-21", "f", "AO3", 0)]
        c = cat(dict(id="R1", points=20, rule_type="distinct_ao", rule_params="n=3; days=7"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertEqual(list(res), ["D"])

    def test_nth_occurrence_and_dates_and_weekday(self):
        rows = [("N", f"2027-04-{d:02d}", f"n{d}", "TCP Sawgrass", 0) for d in (1, 8, 15, 22)]
        c = cat(dict(id="R1", points=30, rule_type="event", rule_params="ao_contains=sawgrass; role=attend; n=3"),
                dict(id="R2", points=10, rule_type="event", rule_params="dates=2027-04-08|2027-04-09"),
                dict(id="R3", points=10, rule_type="event", rule_params="weekday=Thu"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertEqual(placed(res["N"]), {"R1": "2027-04-15", "R2": "2027-04-08", "R3": "2027-04-01"})

    def test_role_attend_excludes_qs(self):
        rows = [("A", "2027-04-01", "x1", "AO", 1)]
        c = cat(dict(id="R1", points=5, rule_type="event", rule_params="ao=AO; role=attend"),
                dict(id="R2", points=10, rule_type="event", rule_params="ao=AO; role=q"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertEqual(list(placed(res["A"])), ["R2"])

    def test_catalog_windows(self):
        rows = [("A", "2027-02-01", "x1", "AO", 0), ("A", "2027-08-01", "x2", "AO2", 0)]
        c = cat(dict(id="R1", points=5, rule_type="event", rule_params="ao=AO", start="2027-03-01"),
                dict(id="R2", points=5, rule_type="event", rule_params="ao=AO2", end="2027-07-31"))
        res, _ = run(att_frame(rows), tabs(c))
        self.assertNotIn("A", res)

    def test_unknown_rule_type_is_a_warning_not_a_crash(self):
        c = cat(dict(id="R1", points=5, rule_type="bogus", rule_params=""))
        _, out = run(att_frame([("A", "2027-02-01", "x1", "AO", 0)]), tabs(c))
        self.assertTrue(any("bogus" in w for w in out["warnings"]))


class EmptyWindows(unittest.TestCase):
    """A rule whose window has no data yet (e.g. before the season starts) must score nobody, not crash."""
    def test_every_rule_type_survives_an_empty_window(self):
        rows = [("A", "2026-06-01", "x1", "AO", 0)]                         # data exists, but only before the season
        c = cat(dict(id="E1", points=5, rule_type="event", rule_params="ao=AO"),
                dict(id="E2", points=5, rule_type="event", rule_params="ao_contains=ao; n=3"),
                dict(id="E3", points=5, rule_type="event", rule_params="weekday=Mon|Tue"),
                dict(id="E4", points=5, rule_type="event", rule_params="role=any; min_day_pax=50; not_ao=Convergence"),
                dict(id="E5", points=5, rule_type="event", rule_params="dates=2027-04-17"),
                dict(id="E6", points=5, rule_type="month_112", rule_params="posts=12; q=1"),
                dict(id="E7", points=5, rule_type="n_in_day", rule_params="n=4; role=q"),
                dict(id="E8", points=5, rule_type="week_pack", rule_params="n=6"),
                dict(id="E9", points=5, rule_type="distinct_ao", rule_params="n=3; days=7"))
        res, out = run(att_frame(rows), tabs(c), today="2027-01-02")
        self.assertEqual(out["pax"], [])
        self.assertEqual(out["warnings"], [])

    def test_season_replay_can_retarget_dates(self):
        rows = [("A", "2026-06-01", "x1", "AO", 0)]
        c = cat(dict(id="E1", points=5, rule_type="event", rule_params="ao=AO"))
        att = att_frame(rows)
        out, _ = S.compute(att, True, tabs(c), dt.date(2026, 12, 21), season_year=2026)
        self.assertEqual([p["name"] for p in out["pax"]], ["A"])


class Exclusions(unittest.TestCase):
    def test_excluded_names_vanish_from_board_form_and_day_counts(self):
        rows = [("F3 South Cary", "2027-02-01", "e1", "AO", 0), ("A", "2027-02-01", "e1", "AO", 0),
                ("B", "2027-02-01", "e2", "AO2", 0)]
        c = cat(dict(id="R1", points=5, rule_type="event", rule_params="ao=AO"),
                dict(id="R2", points=9, rule_type="event", rule_params="role=any; min_day_pax=2"))
        res, out = run(att_frame(rows), tabs(c, settings=[["exclude_pax", "f3 south cary | Nobody"]]))
        self.assertEqual([p["name"] for p in out["pax"]], ["A"])
        self.assertEqual(sorted(out["form_pax"]), ["A", "B"])
        self.assertNotIn("R2", {x["id"] for p in out["pax"] for x in p["completed"]})   # only 2 real people that day
        res, out = run(att_frame(rows), tabs(c))
        self.assertIn("F3 South Cary", res)                                            # without the setting it is listed
        self.assertIn("R2", {x["id"] for x in res["B"]["completed"]})                  # 3 people that day counts B in


class Adjustments(unittest.TestCase):
    def _t(self, adj):
        rows = [("A", "2027-02-01", "e1", "AO", 0), ("B", "2027-02-01", "e1", "AO", 0)]
        c = cat(dict(id="R1", points=20, rule_type="event", rule_params="ao=AO"))
        t = tabs(c)
        t["Adjustments"] = tab(["pax", "achievement_name", "points", "date", "note"], adj)
        return run(att_frame(rows), t)

    def test_penalty_and_bonus_change_points_and_show_up(self):
        res, out = self._t([["a", "Missed the picnic cleanup", "-15", "2027-03-01", "private"],
                            ["A", "Helped set up", "+5", "2027-03-02", ""]])
        a = res["A"]
        self.assertEqual(a["points"], 20 - 15 + 5)
        self.assertEqual(a["base_points"], 20)
        self.assertEqual(a["adjustment_points"], -10)
        self.assertEqual([(x["name"], x["points"]) for x in a["adjustments"]],
                         [("Missed the picnic cleanup", -15), ("Helped set up", 5)])
        self.assertNotIn("private", str(a))                                   # notes stay in the sheet
        self.assertEqual([p["name"] for p in out["pax"]], ["B", "A"])          # B now leads
        self.assertEqual(res["B"]["adjustments"], [])

    def test_a_pax_with_only_an_adjustment_is_listed_and_bad_rows_warn(self):
        res, out = self._t([["B", "x", "oops", "", ""], ["Zed", "Late fee", "-5", "2027-04-01", ""]])
        self.assertEqual(res["Zed"]["points"], -5)
        self.assertEqual(res["B"]["points"], 20)
        self.assertTrue(any("not a number" in w for w in out["warnings"]))
        self.assertTrue(any("'Zed' is not in the attendance data" in w for w in out["warnings"]))


class Ranking(unittest.TestCase):
    def test_ties_share_rank_and_zero_scorers_are_hidden(self):
        rows = [("A", "2027-02-01", "e1", "AO", 0), ("B", "2027-02-01", "e1", "AO", 0), ("C", "2027-02-01", "e2", "ZZ", 0)]
        c = cat(dict(id="R1", points=5, rule_type="event", rule_params="ao=AO"))
        res, out = run(att_frame(rows), tabs(c))
        self.assertEqual([p["name"] for p in out["pax"]], ["A", "B"])
        self.assertEqual([p["rank"] for p in out["pax"]], [1, 1])
        self.assertIn("C", out["form_pax"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
