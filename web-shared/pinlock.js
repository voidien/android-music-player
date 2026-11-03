"use strict";
// A PIN lock for browsers and the phone apps (server/pinlock.py enforces it: a locked session gets 423 from everything
// but unlocking). This side: says when the page is in use (keys, taps, something playing: at most once a minute),
// locks it the moment it goes out of sight with nothing playing (the tab hidden or closed, the app in the background),
// shows the lock (a number pad: phones and TV remotes too) when the server says it's locked, and the Account panel.
//   PinLock.start({ playing: () => bool, tv: bool, onUnlock(), signedOut() })   after sign-in
//   PinLock.show()     (api() calls it on a 423)
//   PinLock.panel(el, toast)   Account → PIN lock
window.PinLock = (() => {
  const cfg = { playing: () => false, tv: false, onUnlock: () => {}, signedOut: () => location.reload() };
  let st = null, last = 0, shown = false, wired = false, busy = false;
  const post = (path, body, keepalive = false) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, credentials: "same-origin",
    body: JSON.stringify(body || {}), keepalive });
  async function state() {
    try { const r = await fetch("/api/lock/state", { credentials: "same-origin" }); if (r.ok) st = await r.json(); } catch { /* the server's away: as it was */ }
    return st;
  }
  function ping(force = false) {
    if (!st?.pin || shown) return;
    const now = Date.now();
    if (!force && now - last < 60000) return;
    last = now;
    post("/api/lock/active", cfg.tv ? { tv: true } : {}).then((r) => { if (r.status === 423) show(); }).catch(() => {});
  }
  function lockNow() {
    if (!st?.pin || cfg.tv || st.exempt || cfg.playing()) return;
    post("/api/lock/now", {}, true).catch(() => {});
  }
  function wire() {
    if (wired) return;
    wired = true;
    for (const ev of ["keydown", "pointerdown", "touchstart", "wheel"]) addEventListener(ev, () => ping(), { capture: true, passive: true });
    setInterval(() => { if (cfg.playing()) ping(true); }, 60000);   // (playing counts as use)
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) lockNow();
      else state().then((s) => { if (s?.locked) show(); });
    });
    addEventListener("pagehide", lockNow);
    document.addEventListener("pause", () => { if (document.hidden) lockNow(); }, true);   // (it stopped while out of sight)
  }
  async function start(c = {}) {
    Object.assign(cfg, c);
    wire();
    await state();
    if (!st) return;
    if (st.locked) show();
    else if (st.pin) ping(true);
  }
  const CSS = `.pinlock{position:fixed;inset:0;z-index:99999;display:grid;place-items:center;background:var(--bg,#0b0f0d);color:var(--text,#fff);font:inherit}
.pinlock .pl-box{width:min(340px,calc(100% - 32px));display:grid;gap:12px;text-align:center}
.pinlock h2{margin:0}.pinlock .pl-dots{font-size:2rem;letter-spacing:.4em;min-height:2.4rem}
.pinlock .pl-pad{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.pinlock .pl-pad button{font:inherit;font-size:1.4rem;padding:14px 0;border-radius:14px;border:1px solid var(--line,#333);background:var(--card,#1a1f1c);color:inherit;cursor:pointer}
.pinlock .pl-pad button:focus-visible,.pinlock .pl-out:focus-visible{outline:3px solid var(--accent,#9fe83a);outline-offset:2px}
.pinlock .pl-msg{min-height:1.3em;color:var(--danger,#ff6b6b)}.pinlock .pl-out{background:none;border:0;color:var(--muted,#aaa);text-decoration:underline;cursor:pointer;font:inherit}
.pinlock input{position:absolute;opacity:0;pointer-events:none;width:1px;height:1px}`;
  function show() {
    if (shown) return;
    shown = true;
    if (!document.getElementById("pinlock-css")) { const s = document.createElement("style"); s.id = "pinlock-css"; s.textContent = CSS; document.head.append(s); }
    let pin = "";
    const el = document.createElement("div");
    el.id = "pinlock"; el.className = "pinlock"; el.setAttribute("role", "dialog"); el.setAttribute("aria-modal", "true"); el.setAttribute("aria-label", "Locked");
    el.innerHTML = `<div class="pl-box"><h2>Locked</h2><div class="muted">Enter your PIN</div>
      <div class="pl-dots" aria-live="polite"></div>
      <input type="password" inputmode="numeric" autocomplete="off" aria-label="PIN" maxlength="8">
      <div class="pl-pad">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => `<button type="button" data-k="${n}">${n}</button>`).join("")}
        <button type="button" data-k="back" aria-label="Delete">⌫</button><button type="button" data-k="0">0</button><button type="button" data-k="ok" aria-label="Unlock">OK</button></div>
      <div class="pl-msg"></div><button type="button" class="pl-out">Forgot it? Sign out</button></div>`;
    (document.fullscreenElement || document.body).append(el);
    const dots = el.querySelector(".pl-dots"), msg = el.querySelector(".pl-msg"), input = el.querySelector("input");
    const draw = () => { dots.textContent = "•".repeat(pin.length) || " "; };
    async function go() {
      if (busy || pin.length < 4) { if (pin.length < 4) msg.textContent = "4 to 8 digits"; return; }
      busy = true;
      try {
        const r = await post("/api/lock/unlock", { pin });
        const d = await r.json().catch(() => ({}));
        if (r.ok && d.ok) { hide(); cfg.onUnlock(); return; }
        if (r.status === 401) { msg.textContent = "Too many wrong PINs: signed out"; setTimeout(() => cfg.signedOut(), 1200); return; }
        pin = ""; draw(); msg.textContent = d.left ? `Wrong PIN (${d.left} ${d.left === 1 ? "try" : "tries"} left)` : (d.error || "Wrong PIN");
      } catch { msg.textContent = "Can't reach your server"; } finally { busy = false; }
    }
    function key(k) {
      msg.textContent = "";
      if (k === "back") pin = pin.slice(0, -1);
      else if (k === "ok") return go();
      else if (/^\d$/.test(k) && pin.length < 8) pin += k;
      draw();
    }
    el.addEventListener("click", (e) => { const b = e.target.closest("[data-k]"); if (b) key(b.dataset.k); });
    el.querySelector(".pl-out").onclick = async () => { try { await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }); } catch { /* (gone anyway) */ } cfg.signedOut(); };
    // a keyboard (or a remote's number keys) types straight in; the page under it hears nothing
    el.addEventListener("keydown", (e) => {
      if (/^\d$/.test(e.key)) { key(e.key); e.preventDefault(); }
      else if (e.key === "Backspace") { key("back"); e.preventDefault(); }
      else if (e.key === "Enter" && !e.target.closest("button")) { go(); e.preventDefault(); }
      e.stopPropagation();
    });
    draw();
    el.querySelector('[data-k="1"]').focus();
    input.blur();
  }
  function hide() { shown = false; document.getElementById("pinlock")?.remove(); last = Date.now(); }

  // Account → PIN lock: set, change or remove the PIN, and the idle time
  async function panel(el, toast) {
    const s = await state();
    if (!s || !el.isConnected) return;
    const mins = (s.choices || [5, 15, 30, 60]).map((m) => `<option value="${m}" ${m === s.idle ? "selected" : ""}>${m < 60 ? `${m} minutes` : "1 hour"}</option>`).join("");
    const cur = s.pin && !s.fresh ? '<input class="field" name="current" type="password" inputmode="numeric" maxlength="8" placeholder="Current PIN" aria-label="Current PIN" autocomplete="off">' : "";
    el.innerHTML = `<h2 class="panel-h">PIN lock</h2>
      <p class="muted small">${cfg.tv ? "TV boxes don't lock. " : ""}With a PIN, this profile's browsers and phone apps lock as soon as the page is out of sight (another tab, the app in the background) with nothing playing, and after the time below without use. Your server enforces it. 5 wrong PINs sign that device out.${s.pin ? "" : " Forgot a PIN later? Sign out and in again with your password: a fresh sign-in can set a new one."}</p>
      ${s.pin ? `<label class="sb-row"><span>Also lock after</span><select class="field select" id="pl-idle" style="max-width:200px">${mins}</select></label>` : ""}
      <form class="row-form" id="pl-form" autocomplete="off">${cur}
        <input class="field" name="pin" type="password" inputmode="numeric" maxlength="8" placeholder="${s.pin ? "New PIN" : "A PIN: 4 to 8 digits"}" aria-label="${s.pin ? "New PIN" : "PIN"}" autocomplete="off">
        <button class="btn small" type="submit">${s.pin ? "Change" : "Set PIN"}</button></form>
      ${s.pin ? `<form class="row-form" id="pl-off" autocomplete="off">${cur}<button class="btn small danger" type="submit">Remove the PIN lock</button></form>` : ""}`;
    const say = (m) => (toast ? toast(m) : alert(m));
    const call = async (path, body) => {
      const r = await post(path, body);
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
      return d;
    };
    el.querySelector("#pl-idle")?.addEventListener("change", async (e) => { try { await call("/api/lock/idle", { idle: +e.target.value }); say("Saved"); } catch (er) { say(er.message); } });
    el.querySelector("#pl-form").onsubmit = async (e) => {
      e.preventDefault();
      const f = e.target;
      try { await call("/api/lock/pin", { pin: f.pin.value, current: f.current?.value, idle: s.idle }); say(s.pin ? "PIN changed" : "PIN lock on"); panel(el, toast); start(cfg); }
      catch (er) { say(er.message); }
    };
    el.querySelector("#pl-off")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await call("/api/lock/pin/remove", { current: e.target.current?.value }); say("PIN lock off"); panel(el, toast); await state(); }
      catch (er) { say(er.message); }
    });
  }
  return { start, show, panel, state: () => st, get locked() { return shown; } };
})();
