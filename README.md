# World's SCaryest Man 2027

A Google Sheet holds the achievements and the logged claims. A small Python job scores everyone from the
stats site's `attendance.parquet` plus the sheet, and publishes two web pages:

- **Results** (`site/index.html`): Leaderboard tab, and My Card tab (points, the PAX right above you and the gap, completed / still-to-earn, your logged claims).
- **Log an achievement** (`site/log.html`): log a manual achievement, and pick which 2 count when a workout qualifies for more.

```
Google Sheet  <--- Apps Script web app <--- log.html (form)
     |                                        ^
     v                                        |
 engine/score.py  (GitHub Action, every 2 hours)  --->  site/data/results.json  --->  index.html
     ^
attendance.parquet (stats site)
```

Nothing is approved before it counts. You can veto after the fact (see "Vetoes and overrides").

---

## Setup (about 30 minutes, once)

### 1. Create the Google Sheet
1. Upload `template/scaryest-2027-sheet.xlsx` to Google Drive, open it, then **File > Save as Google Sheets**.
2. **Share > General access > Anyone with the link > Viewer.** (The scoring job reads it that way. Only you should have edit access.)
3. Copy the sheet id from its URL: `docs.google.com/spreadsheets/d/<THIS PART>/edit`.

The Catalog tab is pre-filled with all 113 achievements from 2026, with the same point values, dated Jan 1 - Dec 31 2027.
50 are set to **Auto** (attend/Q at an AO, TCP Sawgrass x3, a 1-12 every month, 4 Qs in a day, a >50-pax day, Waffle House).
The other 63 are **Manual**, many with a note saying how they could become Auto later.

### 2. Put this folder in a GitHub repository
1. Create a repo (public is simplest, since free GitHub Pages needs a public repo) and push this folder to `main`.
2. **Settings > Pages > Source: GitHub Actions.**
3. **Settings > Secrets and variables > Actions > Variables > New repository variable:** `SHEET_ID` = the id from step 1.

### 3. Run the setup check (important)
**Actions > Refresh results > Run workflow**, tick **"Setup check only"**, and read the log. It prints:
- the columns it found in the attendance file (if a name differs, add a repository variable: `COL_PAX`, `COL_DATE`, `COL_EVENT`, `COL_Q`, `COL_AO`),
- every AO name in the data,
- every Auto achievement that currently matches nobody, with a "did you mean ..." for AO names.

Fix names in the Catalog's `rule_params` until the list looks right. Then run the workflow normally (untick the box). Your Results site goes live at `https://<you>.github.io/<repo>/`.

### 4. Connect the form
1. In the Google Sheet: **Extensions > Apps Script.** Delete the sample code and paste in `apps_script/Code.gs`. Save.
2. *(Optional)* **Project Settings > Script properties > Add:** `SITE_TOKEN` = any random string. Put the same string in `site/config.js` as `LOG_TOKEN`.
3. **Deploy > New deployment > Web app.** Execute as **Me**, who has access **Anyone**. Authorize when asked.
4. Copy the web app URL (ends in `/exec`) into `site/config.js` as `APPS_SCRIPT_URL`. Commit and push.

Until step 4 is done, the log page works but its buttons are switched off.

---

## Running the contest

### Add or change an achievement
Edit the **Catalog** tab. One row per achievement: `id` (unique), `name`, `tier`, `category`, `points`, `source` (Auto/Manual),
`start_date`, `end_date`, `active`, and for Auto: `rule_type` + `rule_params`. New rows appear on the site at the next refresh, and Manual ones appear in the log form's dropdown.
Never delete a row someone has earned. Set `active` to FALSE instead.

### Define an automatic achievement
`rule_params` is `key=value; key=value`. See the **Rule types** tab in the sheet.

| You want | rule_type | rule_params |
|---|---|---|
| Attend an AO | `event` | `ao=Kryptonite; role=attend` |
| Q at an AO | `event` | `ao=Kryptonite; role=q` |
| Post at an AO 3 times | `event` | `ao=Sawgrass; role=attend; n=3` |
| Waffle House (4 or fewer there) | `event` | `ao=Mojo Dojo Casa House; max_pax=4` |
| A big day (more than 50 posted) | `event` | `role=any; min_day_pax=50; not_ao=Convergence` |
| A special event on set dates | `event` | `dates=2027-04-17\|2027-04-24` |
| A 1-12 every month | `month_112` | `posts=12; q=1` |
| 4 Qs in a day | `n_in_day` | `n=4; role=q` |
| 6 workouts in one Mon-Sun week (two on a day count twice; lands on the last one) | `week_pack` | `n=6` (add `role=q` for Qs only, `group=sixpack` so each 6-pack achievement needs its own week) |
| 3 different AOs within 7 days | `distinct_ao` | `n=3; days=7` |

`role`: `attend` = posted without Qing, `q` = Qed, `any` = either. `ao_contains=` matches part of a name.
Anything these can't express (weather, FNG/VQ, who did what outside a workout) stays Manual. If you later add a new column to the data, ask for a new rule type.
After editing rules, run the setup check again to confirm the right people match.

### The 2-achievements-per-workout limit
A "workout" is one PAX at one AO on one date. If more than 2 achievements qualify for it, the engine counts the best-scoring set by default and shows the PAX a banner on their card. They choose their own 2 on the **Pick my 2** tab, which shows each option's points and what the change would cost or gain. Their pick is saved in the **Picks** tab (latest pick wins).
An achievement only counts once all year. If it qualifies at several workouts, the engine puts it at whichever one costs nothing.

### Vetoes and overrides
- **Veto one logged claim:** in **Claims**, type `VETO` in its `status` cell (or select the row and use the **SCaryest** menu).
- **Veto any achievement for a PAX** (including automatic ones) or **award one by hand:** add a row in **Overrides** (`pax`, `achievement_id`, `veto` or `award`, `date`, `note`). Awards ignore the 2-per-workout limit.
- **Penalties and extra points:** in the Sheet use the menu **SCaryest > Add a penalty or adjustment...** (pick the pax, enter points, negative = penalty, and the name shown on their Individual Results). It adds a row to the **Adjustments** tab (`pax`, `achievement_name`, `points`, `date`, `note`). You can also edit or delete those rows by hand. The note stays in the sheet and is not shown on the website. Set the Script Property `RESULTS_URL` (your site's `data/results.json` address) so the dialog can list pax names.
- Changes show up at the next refresh. To refresh now: **Actions > Refresh results > Run workflow**.

### Bonuses
**Bonuses** tab: `scope` is `tier` or `category`, `match` is its name. `points` is for finishing, `first_points` is what the first finisher gets *in total* (ties share it), as in 2026. Bonuses switch on at `catalog_lock_date` in **Settings** (default Oct 1).

---

## Good to know
- The sheet and the published `results.json` are readable by anyone with the links. They contain F3 names, scores and the evidence links people paste.
- The log form can't prove who is submitting. The honor system plus your veto is the safeguard. `SITE_TOKEN` only stops random bots.
- The refresh runs once a day, and again a few minutes after any log, pick or veto (see "Auto refresh" in Code.gs; needs the GH_TOKEN and GH_REPO script properties and one run of installRefreshTrigger). To refresh by hand: Actions > Refresh results > Run workflow.
- Changing a past season: the engine only needs the sheet and the attendance file, so you can score 2026 by pointing a copy at a 2026 sheet.

## Try it without any setup
```
python -m engine.score --sheet-dir tests/demo_sheet --attendance tests/demo_attendance.csv --today 2027-06-15
cd site && python -m http.server 8000      # then open http://localhost:8000
python tests/test_score.py                 # 22 tests
```
The demo uses invented names.
