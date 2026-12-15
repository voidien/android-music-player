"use strict";
// The account pieces both Encore pages share: the sign-in code a TV shows, "Sign in a TV", the app & updates panel,
// the app-lock row, passkeys and the app certificate. Each page calls AccountKit once with what differs:
//   const { TvCode, linkPanel, wireLink, Updates, registerAppCert, appLockPanel, wireAppLock, passkeyPanel, wirePasskeys } = AccountKit({
//     $, esc, api, toast, store, state, tvMode, version, app: "music" | "tv", bridge: () => window.EncoreAndroid,
//     apkUrl, apkFor: "for phones and tablets", reload: () => location.reload(), start: (user) => ... });
window.AccountKit = (cfg) => {
  const { $, esc, api, toast, store } = cfg;
  const TvCode = (() => {
    let poll = null, timer = null;
    async function fresh() {
      try {
        const r = await api("/api/auth/tv-code", { method: "POST", body: {} });
        poll = r.poll;
        const el = $("#gate-code-n"); if (el) el.textContent = r.code;
      } catch { const el = $("#gate-code-n"); if (el) el.textContent = "—"; }
    }
    async function check() {
      if (!$("#gate-code-n") || document.hidden) return;
      if (!poll) return fresh();
      try {
        const r = await api("/api/auth/tv-code/check", { method: "POST", body: { poll } });
        if (r.user) { stop(); cfg.start(r.user); }
      } catch (e) { if (/ran out|410/.test(e.message)) { poll = null; fresh(); } }
    }
    function begin(show = false) {
      if (!cfg.tvMode && !show) return;   // computers and phones: only when asked for
      stop(); fresh();
      timer = setInterval(check, 3000);
    }
    function stop() { clearInterval(timer); timer = null; poll = null; }
    return { begin, stop };
  })();

  // "Sign in a TV" (Account): the code the TV shows -> what's asking -> confirm
  function linkPanel() {
    return `<div class="panel"><h2 class="panel-h">Sign in a TV</h2>
      <p class="muted small" style="margin-top:0">A TV showing a code on its sign-in screen: enter it here to sign it in as you.</p>
      <form class="sb-row" id="link-form" autocomplete="off"><input class="field" id="link-code" placeholder="ABCD-EFGH" maxlength="12" autocapitalize="characters" spellcheck="false" style="max-width:220px">
        <button class="btn accent" type="submit">Sign in the TV</button></form></div>`;
  }
  function wireLink() {
    $("#link-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const code = $("#link-code").value.trim();
      if (!code) return;
      try {
        const r = await api("/api/tv/link", { method: "POST", body: { code } });
        if (!confirm(`Sign in "${r.device}" (asked ${r.asked < 60 ? "just now" : Math.round(r.asked / 60) + " min ago"}) as ${cfg.state.me.username}?`)) return;
        await api("/api/tv/link", { method: "POST", body: { code, confirm: true } });
        $("#link-code").value = "";
        toast("Done: the TV signs in by itself in a moment", 4000);
      } catch (er) { toast(er.message, 5000); }
    });
  }

  const Updates = (() => {
    const APP = cfg.app, B = () => cfg.bridge();
    let info = null, at = 0, watching = null;
    const appCode = () => { try { const m = String(B()?.appVersion?.() || "").match(/(\d+)\s*$/); return m ? +m[1] : 0; } catch { return 0; } };
    // a newer build, with something of this app's own in it (builds that only rebuilt the same app aren't offered)
    const appReady = () => !!B() && appCode() > 0 && (info?.app?.versionCode || 0) > appCode() &&
      (!Array.isArray(info.app.changes) || info.app.changes.some((b) => b.code > appCode() && b.changes?.length));
    const serverReady = () => info?.server?.status?.state === "waiting";
    const pageReady = () => !!info?.version && info.version !== cfg.version;
    const any = () => appReady() || serverReady() || pageReady();
    function badge() {
      const a = $("#avatar"); if (!a) return;
      a.classList.toggle("has-update", any());
      a.setAttribute("aria-label", any() ? "Account and settings (an update is ready)" : "Account and settings");
    }
    async function load(force = false) {
      if (!force && info && Date.now() - at < 30 * 60 * 1000) return info;
      try { info = await api(`/api/updates?app=${APP}`, { timeout: 8000 }); at = Date.now(); } catch { /* keep the last answer */ }
      badge();
      return info;
    }
    // what changed in every build newer than this app (newest first, no repeats)
    function news() {
      const seen = new Set(), code = appCode();
      for (const b of info?.app?.changes || []) if (b.code > code) for (const c of b.changes || []) seen.add(c);
      return [...seen];
    }
    function serverText(u) {
      const st = u?.status;
      if (u?.requested) return "Update requested: starting in a few seconds…";
      if (!st) return "Automatic updates aren't set up. On the server, run once: sudo sh tools/install-auto-update.sh";
      return `${st.message || st.state}${st.at ? ` · checked ${new Date(st.at * 1000).toLocaleString([], { dateStyle: "short", timeStyle: "short" })}` : ""}`;
    }
    // the server's What's new (server/changes.json): every version newer than `since` (all of them: the last few)
    const cmp = (a, b) => { const x = String(a).split(".").map(Number), y = String(b).split(".").map(Number); for (let i = 0; i < 3; i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) - (y[i] || 0); return 0; };
    const serverNews = (since) => (info?.changes || []).filter((c) => !since || cmp(c.version, since) > 0);
    const newsHtml = (list) => list.map((c) => `<div class="upd-ver"><b>Encore ${esc(c.version)}</b>${c.date ? ` <span class="muted small">${esc(c.date)}</span>` : ""}
      <div class="small">${esc(c.title)}</div>${c.notes?.length ? `<ul>${c.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div>`).join("");
    // notes in a menu (a TV's remote can reach it: Account's TV cards are built from buttons): the newest in full, the
    // ones before by their titles (short on a TV)
    function notesMenu(title, sub, list) {
      if (!list.length || !cfg.menu) return;
      const [top, ...rest] = list;
      cfg.menu(`<div class="menu-head"><div><div class="t-title">${esc(title)}</div><div class="t-sub">${esc(sub)}</div>
        <div class="upd-news upd-after">${newsHtml([top])}${rest.map((c) => `<div class="upd-ver small"><b>Encore ${esc(c.version)}</b> ${esc(c.title)}</div>`).join("")}</div></div></div>`,
        [{ label: "OK", icon: "check", run: () => {} }]);
    }
    // once after the server updates: what's new since the version this profile last saw (the server keeps it: one
    // device shows it)
    function afterUpdate() {
      const v = info?.version, was = info?.seen;
      if (!v || !was || !cfg.menu || cmp(v, was) <= 0) return;
      info.seen = v;
      api("/api/updates/seen", { method: "POST", body: { version: v } }).catch(() => {});
      notesMenu("What's new on your server", `Encore ${was} → ${v} · again any time: Account → App & updates`, serverNews(was).slice(0, 3));
    }
    // the new look on this device, in the app (the new look's lib/encore/new-look.ts reads the same keys)
    const NEW_LOOK = "encore.newLook", APP_PLAYER = "encore.next.appPlayer";
    function newLookOn() { try { return localStorage.getItem(NEW_LOOK) === "1"; } catch { return false; } }
    function newLookSet(on) {
      try {
        // (a browser, 0.2.334: no app player to hand to, so only the switch)
        for (const k of B() ? [NEW_LOOK, APP_PLAYER] : [NEW_LOOK]) if (on) localStorage.setItem(k, "1"); else localStorage.removeItem(k);
        if (!on) localStorage.removeItem(APP_PLAYER);
        else sessionStorage.removeItem("encore.today");   // (the new look's menu's Today's page kept this tab here: no longer)
        localStorage.removeItem("encore.newLook.tries");   // (web-tv/app.js NewLook counts the starts that didn't open it)
      } catch { /* none here */ }
    }
    function panel() {
      const native = !!B(), list = news(), shown = list.slice(0, 25);
      const appRow = native
        ? `<div class="sb-row"><span><b>Android app</b> ${esc(B().appVersion?.() || "")}<br><span class="muted small">${appReady() ? `Version ${esc(info.app.versionName)} is ready` : "Up to date"}</span></span>
            ${appReady() ? '<button class="btn accent" id="upd-app">Update</button>' : '<button class="btn" id="upd-check">Check</button>'}</div>
          ${appReady() && shown.length ? `<div class="upd-news"><b>What's new</b><ul>${shown.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>${list.length > shown.length ? `<div class="muted small">…and ${list.length - shown.length} more</div>` : ""}</div>` : ""}`
        : info?.app?.versionCode ? `<div class="sb-row"><span><b>Android app</b><br><span class="muted small">Version ${esc(info.app.versionName)}, ${esc(cfg.apkFor)}</span></span><a class="btn" href="${cfg.apkUrl}" download>Get the app</a></div>` : "";
      const pageRow = pageReady() ? `<div class="sb-row"><span><b>This page</b><br><span class="muted small">Encore ${esc(info.version)} is ready (this is ${esc(cfg.version)})</span></span><button class="btn accent" id="upd-page">Reload</button></div>` : "";
      const srv = info?.server;
      const serverRow = `<div class="sb-row"><span><b>Server</b> Encore ${esc(info?.version || cfg.state.version || "?")}${srv ? `<br><span class="muted small" id="upd-srv-text">${esc(serverText(srv))}</span>` : ""}</span>
        ${srv ? `<button class="btn${serverReady() ? " accent" : ""}" id="upd-server">${serverReady() ? "Update server" : "Check now"}</button>` : ""}</div>
        ${srv?.coming?.length ? `<div class="sb-row"><span><b>The update waiting</b><br><span class="muted small">Encore ${esc(srv.coming[0].version)}: ${esc(srv.coming[0].title)}</span></span>
          <button class="btn" id="upd-coming">What's coming</button></div>` : ""}
        ${info?.changes?.length ? `<div class="sb-row"><span><b>What's new on the server</b><br><span class="muted small">Encore ${esc(info.changes[0].version)}: ${esc(info.changes[0].title)}</span></span>
          <button class="btn" id="upd-news">What's new</button></div>` : ""}`;
      const serverAddr = native ? `<div class="sb-row"><span><b>Connected to</b><br><span class="muted small">${esc(location.host)}</span></span><button class="btn" id="upd-change">Change server</button></div>` : "";
      // Encore TV's new look (/next/, docs/ui-overhaul-research.md section 8): a peek in a browser; in the Encore TV app
      // (0.2.278, the owner's N48) a switch for this device: the app opens at it (web-tv/app.js NewLook), its own player
      // plays (the new look's bridge, encore.next.appPlayer), and its Settings bring you back. Encore's source, for
      // anyone signed in (its licence, the AGPL-3.0: server/app.py source_archive)
      const newLook = newLookOn();
      const nextRow = cfg.app !== "tv" ? ""
        : native ? `<div class="sb-row"><span><b>Encore TV's new look</b><br><span class="muted small">${newLook ? "On for this device: the app opens at it" : "Being built: try it on this device (the app opens at it; its Settings → Account bring you back)"}</span></span><button class="btn" id="upd-next-app" data-on="${newLook ? 1 : 0}">${newLook ? "Turn off" : "Try it"}</button></div>`
        : `<div class="sb-row"><span><b>Encore TV's new look</b><br><span class="muted small">${newLook ? "Opens first in this browser (its menu's Today's page comes back here)" : "Being built: a peek at what's coming, or open it first in this browser"}</span></span>
            <span class="link-acts"><a class="btn" href="/next/" id="upd-next">Try it</a><button class="btn" id="upd-next-app" data-on="${newLook ? 1 : 0}">${newLook ? "Turn off" : "Open it first here"}</button></span></div>`;
      const sourceRow = `<div class="sb-row"><span><b>Source code</b><br><span class="muted small">${native ? `Encore's code, under the GNU AGPL-3.0: in a browser, ${esc(location.host)}/api/source` : "Encore's code, under the GNU AGPL-3.0: yours to read and change"}</span></span>${native ? "" : '<a class="btn" href="/api/source" download>Download</a>'}</div>`;
      return `<div class="panel upd-panel"><h2 class="panel-h">App &amp; updates${any() ? ' <span class="upd-dot" aria-hidden="true"></span>' : ""}</h2>${appRow}${pageRow}${serverRow}${serverAddr}${nextRow}${sourceRow}</div>`;
    }
    // Reload (and after Update server): the page's copies the service worker keeps are dropped first, so the new page
    // comes from the server, not the copy it kept (the owner, 2026-12-11: after updating the server, Reload didn't put
    // the new page on); its new worker is asked for too
    async function fresh() {
      try {
        await (await navigator.serviceWorker?.getRegistration("/"))?.update();
        for (const k of await caches.keys()) if (/^(tv|en)-shell-/.test(k)) await caches.delete(k);
      } catch { /* no service worker here (the apps): nothing kept */ }
      cfg.reload();
    }
    // the server restarts itself: follow along, then load the new page
    function follow(redraw) {
      clearInterval(watching);
      const was = info?.version, until = Date.now() + 5 * 60 * 1000;
      watching = setInterval(async () => {
        await load(true);
        if (!$("#upd-srv-text") && Date.now() > until) return clearInterval(watching);
        if (info?.version && was && info.version !== was) { clearInterval(watching); toast(`Server updated to Encore ${info.version}`); setTimeout(fresh, 1500); return; }
        const t = $("#upd-srv-text"); if (t) t.textContent = serverText(info?.server);
        if (Date.now() > until || (!info?.server?.requested && info?.server?.status?.state !== "updating" && info?.server?.status?.state !== "checking")) { clearInterval(watching); redraw(); }
      }, 5000);
    }
    function wire(redraw) {
      $("#upd-app")?.addEventListener("click", () => { try { (B().installUpdate || B().checkForUpdate).call(B()); if (location.protocol === "https:") toast("Downloading the update…"); } catch { toast("Couldn't start the update"); } });
      $("#upd-check")?.addEventListener("click", async (e) => { e.target.disabled = true; await load(true); if (appReady()) redraw(); else { try { B().checkForUpdate(); } catch { toast("Up to date"); } e.target.disabled = false; } });
      $("#upd-page")?.addEventListener("click", () => fresh());
      $("#upd-news")?.addEventListener("click", () => notesMenu("What's new on your server", `Encore ${info.version}`, (info.changes || []).slice(0, 6)));
      $("#upd-coming")?.addEventListener("click", () => notesMenu("What the update brings", `Encore ${info.version} → ${info.server.coming[0].version}`,
        [...info.server.coming].sort((a, b) => cmp(b.version, a.version)).slice(0, 6)));
      $("#upd-change")?.addEventListener("click", () => B().changeServer());
      $("#upd-next-app")?.addEventListener("click", () => {
        if (newLookOn()) { newLookSet(false); toast(B() ? "The app opens at today's page again" : "Today's page opens first again here"); redraw(); }
        else { newLookSet(true); location.assign("/next/"); }
      });
      $("#upd-server")?.addEventListener("click", async (e) => {
        e.target.disabled = true;
        try { info.server = await api("/api/admin/update-encore", { method: "POST" }); $("#upd-srv-text").textContent = serverText(info.server); follow(redraw); }
        catch (er) { toast(er.message); e.target.disabled = false; }
      });
    }
    return { load, badge, panel, wire, afterUpdate };
  })();

  // The Android apps: an admin signing in tells the server the app's certificate, so Android lets the
  // app use this server's passkeys (the server publishes it at /.well-known/assetlinks.json)
  async function registerAppCert(user) {
    const B = cfg.bridge();
    if (!user?.is_admin || typeof B?.appCert !== "function") return;
    const c = B.appCert();
    if (!c || store.get("appCert", "") === c) return;
    try { await api("/api/passkey/app-cert", { method: "POST", body: JSON.parse(c) }); store.set("appCert", c); } catch { /* next time */ }
  }
  // Account → App lock (the Android apps): fingerprint, face or screen lock when the app opens
  function appLockPanel() {
    const B = cfg.bridge();
    if (!B?.appLockSupported?.()) return "";
    return `<div class="panel"><h2 class="panel-h">App lock</h2><label class="sb-row"><span>Ask for fingerprint, face or screen lock<br><span class="muted small">When Encore opens, and when you come back to it after half a minute away. Playback carries on.</span></span>
      <input type="checkbox" id="acc-lock" ${B.appLock() ? "checked" : ""}></label></div>`;
  }
  function wireAppLock() {
    const box = $("#acc-lock"); if (!box) return;
    const B = cfg.bridge();
    window.__appLockDone = (on, err) => { box.checked = !!on; box.disabled = false; toast(err || (on ? "App lock is on" : "App lock is off")); };
    box.onchange = () => { box.disabled = true; B.setAppLock(box.checked); };
  }

  // Account → Passkeys: sign in with a fingerprint, face or PIN (passkey.js)
  function passkeyPanel() {
    if (!window.Passkey?.supported()) return "";
    return `<div class="panel" id="acc-pk"><h2 class="panel-h">Passkeys</h2>
      <p class="muted small" style="margin-top:0">Sign in with your fingerprint, face or screen lock instead of a password. Each device keeps its own passkey; your password still works.</p>
      <div id="pk-list" class="muted small">Loading…</div>
      <div class="actions"><button class="btn" id="pk-add">Add a passkey on this device</button></div>
      ${window.SiteLock?.supported() ? `<label class="sb-row"><span>Lock this site on this device<br><span class="muted small">Ask for your passkey when it opens, and when you come back after a few minutes away.</span></span>
        <input type="checkbox" id="pk-lock" ${SiteLock.enabled() ? "checked" : ""}></label>` : ""}</div>`;
  }
  async function wirePasskeys() {
    const box = $("#pk-list"); if (!box) return;
    const when = (t) => (t ? new Date(t * 1000).toLocaleDateString() : "never used");
    const draw = (list) => {
      box.innerHTML = list.length ? list.map((p) => `<div class="sb-row"><span>${esc(p.name)}<br><span class="muted small">${p.site === "tv" ? "Encore TV" : "Encore"} · added ${esc(when(p.created))} · ${esc(when(p.last_used))}</span></span>
        <button class="btn small danger" data-pk-del="${p.id}">Remove</button></div>`).join("") : "No passkeys yet.";
    };
    try { draw((await Passkey.list(api)).passkeys); } catch (e) { box.textContent = e.message; }
    box.onclick = async (e) => {
      const b = e.target.closest("[data-pk-del]"); if (!b || !confirm("Remove this passkey?")) return;
      try { draw((await Passkey.remove(api, b.dataset.pkDel)).passkeys); toast("Passkey removed"); } catch (er) { toast(er.message); }
    };
    const lockBox = $("#pk-lock");
    if (lockBox) lockBox.onchange = async () => {
      lockBox.disabled = true;
      try {
        if (lockBox.checked) { await SiteLock.turnOn(api); toast("Locked from now on"); }
        else { SiteLock.set(false); toast("Lock is off"); }
      } catch (er) { lockBox.checked = false; toast(er.message); }
      lockBox.disabled = false;
    };
    const add = $("#pk-add");   // (gone when the page moved on while the list loaded)
    if (add) add.onclick = async () => {
      try { draw((await Passkey.register(api)).passkeys); toast("Passkey added: next time, sign in with it"); } catch (er) { toast(er.message); }
    };
  }
  return { TvCode, linkPanel, wireLink, Updates, registerAppCert, appLockPanel, wireAppLock, passkeyPanel, wirePasskeys };
};
