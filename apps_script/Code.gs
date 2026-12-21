/**
 * World's SCaryest Man - form endpoint.
 * Paste into the contest Google Sheet: Extensions > Apps Script. Then Deploy > New deployment >
 * Web app, "Execute as: Me", "Who has access: Anyone". Paste the /exec URL into site/config.js.
 *
 * What it does: the website POSTs a "claim" or a "pick"; this appends a row to the Claims or Picks tab.
 * Nothing needs approval. To veto a claim, type VETO in its status column (or use the SCaryest menu).
 */
const MAX_PER_HOUR = 40;                         // submissions per pax per hour (spam brake)

function doGet() { return out_({ ok: true, service: "scaryest" }); }

function doPost(e) {
  const lock = LockService.getScriptLock();
  try {
    const body = JSON.parse((e.postData && e.postData.contents) || "{}");
    const token = PropertiesService.getScriptProperties().getProperty("SITE_TOKEN");
    if (token && body.token !== token) return out_({ ok: false, error: "Not authorized." });

    const cache = CacheService.getScriptCache();
    if (body.client_id && cache.get("id:" + body.client_id)) return out_({ ok: true, duplicate: true });

    const pax = clean_(body.pax, 40);
    if (!pax) return out_({ ok: false, error: "Choose your name." });
    const rateKey = "rate:" + pax.toLowerCase();
    const n = Number(cache.get(rateKey) || 0);
    if (n >= MAX_PER_HOUR) return out_({ ok: false, error: "Too many submissions. Try again later." });

    lock.waitLock(20000);
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    let result;
    if (body.type === "claim") result = addClaim_(ss, body, pax);
    else if (body.type === "pick") result = addPick_(ss, body, pax);
    else result = { ok: false, error: "Unknown request." };

    if (result.ok) {
      markDirty_();
      cache.put(rateKey, String(n + 1), 3600);
      if (body.client_id) cache.put("id:" + body.client_id, "1", 600);
    }
    return out_(result);
  } catch (err) {
    return out_({ ok: false, error: "Something went wrong: " + err.message });
  } finally {
    try { lock.releaseLock(); } catch (x) {}
  }
}

function addClaim_(ss, b, pax) {
  const cat = catalogRow_(ss, String(b.achievement_id || ""));
  if (!cat) return { ok: false, error: "That achievement doesn't exist." };
  if (cat.source !== "manual") return { ok: false, error: "That one is calculated automatically. Nothing to log." };
  if (!cat.active) return { ok: false, error: "That achievement isn't active." };
  const d = parseIso_(b.date);
  if (!d) return { ok: false, error: "Enter a valid date." };
  const today = new Date(); today.setDate(today.getDate() + 1);          // one day of slack for time zones
  if (d > today) return { ok: false, error: "That date is in the future." };
  if (cat.start && d < cat.start) return { ok: false, error: "That was before this achievement opened." };
  if (cat.end && d > cat.end) return { ok: false, error: "That was after this achievement closed." };
  append_(ss.getSheetByName("Claims"), [
    stamp_(), pax, cat.id, cat.name, b.date, clean_(b.ao, 60), clean_(b.evidence, 300), clean_(b.note, 500), ""
  ], [5]);
  return { ok: true };
}

function addPick_(ss, b, pax) {
  const d = parseIso_(b.date);
  if (!d) return { ok: false, error: "Bad date." };
  const ids = [clean_(b.pick1, 20), clean_(b.pick2, 20)];
  for (const id of ids) if (id && !catalogRow_(ss, id)) return { ok: false, error: "Unknown achievement in your pick." };
  if (ids[0] && ids[0] === ids[1]) return { ok: false, error: "Pick two different achievements." };
  append_(ss.getSheetByName("Picks"), [
    stamp_(), pax, b.date, clean_(b.ao, 60), ids[0], ids[1], clean_(b.pick1_name, 120), clean_(b.pick2_name, 120)
  ], [3]);
  return { ok: true };
}

// ---------------------------------------------------------------- helpers
function catalogRow_(ss, id) {
  const sh = ss.getSheetByName("Catalog");
  const v = sh.getDataRange().getValues();
  const head = v[0].map(function (x) { return String(x).trim().toLowerCase(); });
  const ix = function (k) { return head.indexOf(k); };
  for (let i = 1; i < v.length; i++) {
    if (String(v[i][ix("id")]).trim() !== id) continue;
    const act = String(v[i][ix("active")]).trim().toLowerCase();
    return {
      id: id, name: String(v[i][ix("name")]),
      source: String(v[i][ix("source")]).trim().toLowerCase(),
      active: act === "" || act === "true" || act === "yes",
      start: toDate_(v[i][ix("start_date")]), end: toDate_(v[i][ix("end_date")]),
    };
  }
  return null;
}
function toDate_(x) { if (x instanceof Date) return x; return parseIso_(String(x)); }
function parseIso_(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return isNaN(d) ? null : d;
}
function stamp_() { return Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd HH:mm:ss"); }
// Stops anything a pax types from being run as a spreadsheet formula.
function clean_(s, max) {
  s = String(s == null ? "" : s).replace(/[\r\n\t]+/g, " ").trim().slice(0, max);
  return /^[=+\-@]/.test(s) ? "'" + s : s;
}
function append_(sheet, row, textCols) {
  const r = sheet.getLastRow() + 1;
  (textCols || []).forEach(function (c) { sheet.getRange(r, c).setNumberFormat("@"); });   // keep ISO dates as text
  sheet.getRange(r, 1, 1, row.length).setValues([row]);
}
function out_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }

// ---------------------------------------------------------------- commissioner menu
function onOpen() {
  SpreadsheetApp.getUi().createMenu("SCaryest")
    .addItem("Veto the selected claim", "vetoSelected")
    .addItem("Un-veto the selected claim", "unvetoSelected")
    .addToUi();
}
function setStatus_(value) {
  const sh = SpreadsheetApp.getActiveSheet();
  if (sh.getName() !== "Claims") { SpreadsheetApp.getUi().alert("Select a row on the Claims tab first."); return; }
  const head = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0].map(function (x) { return String(x).toLowerCase(); });
  const col = head.indexOf("status") + 1;
  const rows = sh.getActiveRange();
  for (let r = rows.getRow(); r < rows.getRow() + rows.getNumRows(); r++) if (r > 1) sh.getRange(r, col).setValue(value);
}
function vetoSelected() { setStatus_("VETO"); markDirty_(); flushRefresh(); }
function unvetoSelected() { setStatus_(""); markDirty_(); flushRefresh(); }

// ---------------------------------------------------------------- refresh the website after changes
// A claim, a pick or a veto marks the data "dirty". A timer (installed once with installRefreshTrigger)
// checks every 5 minutes and, if dirty, asks GitHub to run the "Refresh results" workflow. Many logs close
// together therefore cause ONE run. Needs Script Properties: GH_TOKEN (fine-grained token, Actions: read and
// write on this repo only) and GH_REPO (like roberthofheimer/worlds-scaryest-man). Optional: GH_WORKFLOW
// (default refresh.yml), GH_REF (default main). Without GH_TOKEN nothing breaks; the daily run still happens.
function markDirty_() { try { PropertiesService.getScriptProperties().setProperty("REFRESH_DIRTY", String(Date.now())); } catch (x) {} }

function flushRefresh() {
  const props = PropertiesService.getScriptProperties();
  if (!props.getProperty("REFRESH_DIRTY")) return;
  const token = props.getProperty("GH_TOKEN"), repo = props.getProperty("GH_REPO");
  if (!token || !repo) return;
  const wf = props.getProperty("GH_WORKFLOW") || "refresh.yml", ref = props.getProperty("GH_REF") || "main";
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;
  try {
    const resp = UrlFetchApp.fetch("https://api.github.com/repos/" + repo + "/actions/workflows/" + wf + "/dispatches", {
      method: "post", contentType: "application/json", muteHttpExceptions: true,
      headers: { Authorization: "Bearer " + token, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" },
      payload: JSON.stringify({ ref: ref }),
    });
    if (resp.getResponseCode() === 204) props.deleteProperty("REFRESH_DIRTY");
    else console.error("GitHub dispatch failed: " + resp.getResponseCode() + " " + resp.getContentText().slice(0, 300));
  } finally { lock.releaseLock(); }
}

// Run this once from the editor (select it in the function drop-down, click Run).
function installRefreshTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (t) { if (t.getHandlerFunction() === "flushRefresh") ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger("flushRefresh").timeBased().everyMinutes(5).create();
}
// Run this once to test the token: it forces a refresh right now.
function testRefreshNow() { markDirty_(); flushRefresh(); }
