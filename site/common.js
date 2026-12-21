// Shared helpers for the Results and Log pages. No dependencies.
(function () {
  const cfg = window.SCARYEST || {};
  async function loadResults() {
    if (window.__RESULTS__) return window.__RESULTS__;           // inlined preview
    const r = await fetch(cfg.RESULTS_URL || "data/results.json", { cache: "no-store" });
    if (!r.ok) throw new Error("Could not load results (" + r.status + ")");
    return r.json();
  }
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return e;
  }
  const fmt = (n) => Number(n).toLocaleString("en-US");
  function fmtDate(iso, withYear) {
    if (!iso) return "";
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-US", withYear ? { month: "short", day: "numeric", year: "numeric" } : { month: "short", day: "numeric" });
  }
  function updated(iso) {
    const d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }
  window.SC = { cfg, loadResults, h, fmt, fmtDate, updated, store };
})();
