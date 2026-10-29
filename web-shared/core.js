"use strict";
// The small helpers both Encore pages share (loaded before app.js; each page destructures what it uses):
//   const { esc, enc, fmtBytes, fmtTime, store, Features, PageErrors } = EncoreCore;
window.EncoreCore = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const enc = encodeURIComponent;
  const fmtBytes = (n) => {
    if (!n) return "0 B";
    const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return `${n.toFixed(n >= 10 || i === 0 ? 0 : 1)} ${u[i]}`;
  };
  const fmtTime = (s) => {
    if (!isFinite(s) || s < 0) s = 0;
    s = Math.round(s);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(sec).padStart(2, "0")}`;
  };
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* ignore */ } },
    del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
  };

  // New features the server has switched on (ENCORE_FEATURES; docs/feature-ideas.md)
  const Features = (() => {
    let on = new Set();
    return { set: (list) => { if (Array.isArray(list)) on = new Set(list); }, has: (f) => on.has(f) };
  })();

  // Script errors go to the server: the admin sees them under Profiles & server → Recent problems (a few per visit)
  const PageErrors = (() => {
    let sent = 0;
    function send(message, source, line, stack) {
      if (sent++ >= 5) return;
      fetch("/api/errors", { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
        body: JSON.stringify({ message: String(message || "error").slice(0, 300), source: String(source || "").replace(location.origin, "").slice(0, 80),
          line: Number.isInteger(line) ? line : undefined, stack: String(stack || "").split("\n").slice(1, 5) }) }).catch(() => {});
    }
    window.addEventListener("error", (e) => { if (e.message) send(e.message, e.filename, e.lineno, e.error?.stack); });
    // promises: only programming mistakes (network trouble already shows as a message on the page)
    window.addEventListener("unhandledrejection", (e) => {
      if (e.reason instanceof TypeError || e.reason instanceof ReferenceError) send(e.reason.message, "promise", undefined, e.reason.stack);
    });
    return { send };
  })();
  return { esc, enc, fmtBytes, fmtTime, store, Features, PageErrors };
})();
