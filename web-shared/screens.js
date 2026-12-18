"use strict";
// Casting to another of your screens (a TV box, a computer, a phone signed in to the same profile):
// ONE implementation for Encore (songs) and Encore TV (videos). Each page calls ScreenKit(config) once, and
// gets back the screen side (Screen), the phone side (Cast: the bar on every page, the line to the screen),
// the pickers, and the remote page's shared wiring. What differs between the apps is in the config:
//
//   deps      the page's own helpers: api, store, toast, enc, esc, $, setIcon, Menu, tvMode
//   prefix    "/api/screens" (Encore) or "/api/tv/screens" (Encore TV): the server's routes for this app
//   keys      localStorage names {id, name, on, cast}
//   item      the field that holds what's playing in a state: "track" or "video"
//   screen    this device as a screen: {defName(), state() -> what to report, handle(c, {drive}), onStart()}
//   cast      the phone side: {emptySub, armedText(sc), appState(sc, st) -> what the Android notification shows,
//             bridge() -> the app's bridge, stopLocal() -> stop what plays here, none: "No screen found…",
//             what(sc) -> the line for a screen in the list, onText(sc, text)? -> a text box opened (or closed: null)
//             on the screen (Encore TV: Type with your phone), pair()? -> open the page that pairs with another
//             profile's TV by its code (Encore TV: #/pair)}
//   chrome    optional, the Chromecast as a screen (Encore TV runs its list itself): {available(), screen(),
//             first(sc), cmd(body), leave(), stop()}. Encore sends a Chromecast through its player instead (AudioOut).
//
// To change how casting behaves for both apps, edit this file. The page tests that cover it:
// tests/tv_web_test.mjs, tests/native_bridge_test.mjs, tests/music_cast_test.mjs.
window.ScreenKit = (cfg) => {
  const { api, store, toast, enc, esc, $, setIcon, Menu, tvMode } = cfg.deps;
  const P = cfg.prefix, K = cfg.keys, ITEM = cfg.item, chrome = cfg.chrome || null;
  const screenCmd = (sc, body) => api(`${P}/${sc.id}/command`, { method: "POST", body });
  const itemOf = (x) => (x ? x[ITEM] : undefined);

  // ----------------------------------------------------------------- this device as a screen
  // While the page is open it listens for its profile's phones on one event stream. It reports what it plays
  // only while a phone is driving it (every 5 s, for 10 minutes after the last command).
  const Screen = (() => {
    const S = cfg.screen;
    let es = null, driven = 0, timer = null, again = null, wait = 2000, lost = false;
    const id = () => {
      let v = store.get(K.id, "");
      if (!/^[A-Za-z0-9_-]{8,40}$/.test(v)) { v = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => (b % 36).toString(36)).join(""); store.set(K.id, v); }
      return v;
    };
    const name = () => store.get(K.name, "") || S.defName();
    const enabled = () => store.get(K.on, tvMode);
    function report() {
      if (Date.now() - driven > 600000) { clearInterval(timer); timer = null; return; }
      api(`${P}/${id()}/state`, { method: "POST", body: S.state() }).catch(() => {});
    }
    function drive() { driven = Date.now(); setTimeout(report, 400); if (!timer) timer = setInterval(report, 5000); }
    async function handle(c) {
      if (c.type !== "command") return;
      drive();
      await S.handle(c, { stopDriving: () => { driven = 0; } });
    }
    function start() {
      stop();
      if (!enabled() || !window.EventSource) { S.onStart?.(false, id()); return; }
      listen();
      S.onStart?.(true, id());
    }
    // A stream the server answers with an error (Tailscale's 502 while the server restarts after an update, a 503 when
    // too many are open) is closed for good by the browser: it's opened again here, 2 s later, then twice as long each
    // time up to a minute (at once when the device is back online). While it's closed this isn't a screen (listening is
    // false); back after any break, the page says again what it's playing (onStart).
    function listen() {
      const e = es = new EventSource(`${P}/events?id=${id()}&name=${enc(name())}${tvMode ? "&tv=1" : ""}`);   // (tv: a TV, not a phone or computer used as a screen: the owner's w2)
      e.onopen = () => { wait = 2000; if (lost) { lost = false; S.onStart?.(true, id()); } };
      e.onmessage = (m) => { try { handle(JSON.parse(m.data)); } catch { /* ignore */ } };
      e.onerror = () => {
        if (es !== e) return;
        lost = true;
        if (e.readyState !== EventSource.CLOSED) return;   // (the browser tries again by itself)
        e.close(); es = null;
        clearTimeout(again); again = setTimeout(() => { again = null; if (!es && enabled()) listen(); }, wait);
        wait = Math.min(wait * 2, 60000);
      };
    }
    window.addEventListener("online", () => { if (!es && again) { clearTimeout(again); again = null; wait = 2000; listen(); } });
    function stop() { clearTimeout(again); again = null; wait = 2000; lost = false; if (es) { es.close(); es = null; } }
    // run(c): a command that reached this device another way (Encore TV: one the new look handed today's page, #/from-phone)
    return { start, stop, id, name, enabled, run: handle, get listening() { return !!es; },
      setEnabled(on) { store.set(K.on, !!on); start(); }, setName(n) { store.set(K.name, n.slice(0, 60)); start(); } };
  })();

  // ----------------------------------------------------------------- the pickers
  function chooseOne(title, items) {
    return new Promise((done) => {
      let picked = null;
      Menu.show(`<div class="menu-title">${esc(title)}</div>`, items.map((x) => ({ ...x, run: () => { picked = x.value; done(x.value); } })));
      const off = setInterval(() => { if (!Menu.isOpen()) { clearInterval(off); setTimeout(() => { if (!picked) done(null); }, 50); } }, 200);
    });
  }
  // pick one of this profile's open screens (each says what it's playing), or the Chromecast
  const PAIR = "pair", HELP = "help";
  async function pickScreen(title = "Play on") {
    let screens = [];
    try { screens = (await api(P)).screens.filter((x) => x.id !== Screen.id()); } catch (e) { toast(e.message); return null; }
    const cc = !!chrome && chrome.available() && !tvMode;
    // (a TV on another profile: pair with the code it shows, Account → Pair a phone on it)
    const pair = cfg.cast.pair && !tvMode ? [{ label: cfg.cast.pairLabel || "Pair with a TV's code…", sub: cfg.cast.pairSub || "A TV on another profile: Account → Pair a phone, on the TV", icon: "phone", value: PAIR }] : [];
    if (!screens.length && !cc && !pair.length) { toast(cfg.cast.none, 5000); return null; }
    const what = cfg.cast.what;
    const items = screens.length || cc ? [...screens.map((sc) => ({ label: `${sc.name} · ${what(sc)}`, icon: "cast", value: sc })),
      ...(cc ? [{ label: "Chromecast…", icon: "cast", value: chrome.screen() }] : []), ...pair]
      : [...pair, { label: "How to add a screen", icon: "info", value: HELP }];
    const got = await chooseOne(screens.length || cc ? title : "No screen found", items);
    if (got === PAIR) { cfg.cast.pair(); return null; }
    if (got === HELP) { toast(cfg.cast.none, 8000); return null; }
    return got;
  }
  // just the remote for what it's playing (it starts telling this device where it is)
  async function takeOver(sc) {
    await screenCmd(sc, { cmd: "hello" });
    await cfg.cast.stopLocal();
    Cast.start(sc, { [ITEM]: itemOf(sc.now), pos: sc.now?.pos || 0, playing: !!sc.now?.playing });
    location.hash = `#/remote/${enc(sc.id)}`;
  }
  // the cast button at the top: pick the screen before the media (or, while casting, open its remote);
  // `sendCurrent` (Encore): with something playing, send that instead
  async function castFirst(sendCurrent) {
    if (Cast.screen) { location.hash = `#/remote/${enc(Cast.screen.id)}`; return; }
    if (typeof sendCurrent === "function" && (await sendCurrent())) return;   // (a click event isn't one)
    const sc = await pickScreen("Cast to");
    if (!sc) return;
    if (sc.chromecast) { await chrome.first(sc); return; }
    const now = itemOf(sc.now);
    if (now) {
      const how = await chooseOne(`${sc.name} is playing “${now.title}”`, [
        { label: "Take over: control it from here", icon: "play", value: "control" },
        { label: `Pause it and pick another ${cfg.cast.noun}`, icon: "cast", value: "new" }]);
      if (!how) return;
      if (how === "control") return takeOver(sc).catch((e) => toast(e.message));
      await screenCmd(sc, { cmd: "hold" }).catch(() => {});   // (it goes back to it when casting ends)
    }
    Cast.start(sc, {}, true);   // (armed: the bar says where things will play, not what the screen had on)
    screenCmd(sc, { cmd: "hello" }).catch(() => {});
    toast(cfg.cast.armedText(sc), 5000);
  }

  // ----------------------------------------------------------------- the phone side
  // While you're casting, a bar on every page (like the corner player) says what's on and takes you to the
  // remote. Remembered on this device, so it's back after the app reopens.
  const Cast = (() => {
    let sc = null, st = {}, es = null, armed = false;   // armed: a screen picked first, nothing sent to it yet
    let tx = null;                                      // the text box open on the screen ({field, label, kind, value}), or null
    let lost = 0, retryT = null;                        // lost: when the line to the screen went (0: it's fine)
    const subs = new Set(), tsubs = new Set();
    function setText(t) { tx = t || null; tsubs.forEach((f) => f(tx)); cfg.cast.onText?.(sc, tx); }
    function draw() {
      tellApp();   // (the app's notification: what's on the screen, or gone when casting ends)
      const on = !!sc && !location.hash.startsWith("#/remote/");
      $("#castbar").hidden = !on;
      document.body.classList.toggle("has-cast", on);
      if (!sc) return;
      const it = itemOf(st);
      $("#cast-title").textContent = it?.title || `Casting to ${sc.name}`;
      $("#cast-sub").textContent = lost ? `Reconnecting to ${sc.name}…` : it ? `Playing on ${sc.name}` : cfg.cast.emptySub;
      $("#top-cast")?.classList.toggle("on", !!sc);
      setIcon($("#cast-play"), st.playing ? "pause" : "play");
    }
    // the Android app's notification (and lock screen) shows and drives the screen too
    function tellApp() {
      const B = cfg.cast.bridge();
      if (typeof B?.castState !== "function") return;
      try {
        const o = sc && itemOf(st) ? cfg.cast.appState(sc, st) : null;
        B.castState(o ? JSON.stringify(o) : "null");
      } catch { /* older app */ }
    }
    window.addEventListener("encore-cast", (e) => {   // from the notification's buttons
      const c = e.detail?.cmd; if (!sc || !c) return;
      if (c === "pause" || c === "resume") { st.playing = c === "resume"; draw(); cmd({ cmd: c }); }
      else if (c === "seek") cmd({ cmd: "seek", at: Math.max(0, (e.detail.at || 0) / 1000) });
      else if (c === "next" || c === "previous" || c === "stop") { cmd({ cmd: c }); if (c === "stop") end(); }
    });
    // what the screen plays, as it changes. It only says while a phone drives it, so "hello" on every
    // (re)connect and every few minutes: the remote never drifts, and what's on keeps playing.
    function listen() {
      es?.close();
      clearTimeout(retryT);
      if (sc.chromecast) return;   // (the Chromecast tells the page's own runner, which tells push)
      const my = es = new EventSource(`${P}/${enc(sc.id)}/watch`);
      my.onopen = () => { setLost(false); hello(); };
      my.onmessage = (e) => {
        let m; try { m = JSON.parse(e.data); } catch { return; }
        if (m.type === "state") {
          setLost(false);
          if (!m[ITEM] && st[ITEM]) return;   // (a screen not reporting yet: keep what's known)
          if (armed) return;                  // (what it had on before: not what you're casting)
          st = m; draw(); subs.forEach((f) => f(st));
        } else if (m.type === "text") setText(m.text);   // (a text box opened or closed on it: typing from this phone)
        else if (m.type === "gone") reconnect();
      };
      my.onerror = () => { if (my === es && my.readyState === EventSource.CLOSED) reconnect(); };   // (otherwise it retries by itself)
    }
    const hello = () => { if (sc && !sc.chromecast && !armed) screenCmd(sc, { cmd: "hello" }).catch(() => {}); };
    setInterval(hello, 240000);
    // the line to the screen broke: find it again (it may be reconnecting itself), for up to 2 minutes
    async function reconnect(now = false) {
      if (!sc || sc.chromecast) return;
      es?.close(); es = null;
      setLost(true);
      clearTimeout(retryT);
      let found = null;
      try { found = (await api(P)).screens.find((x) => x.id === sc?.id); } catch { /* offline for now */ }
      if (!sc) return;
      if (found) { sc.name = found.name; if ((found.text?.field || null) !== (tx?.field || null)) setText(found.text); listen(); return; }
      if (!now && Date.now() - lost > 120000) { toast(`${sc.name} went away`); end(); return; }
      retryT = setTimeout(reconnect, 5000);
    }
    // back to the screen by hand (the remote's Reconnect): what it's playing goes on undisturbed
    async function refresh() {
      if (!sc || sc.chromecast) return;
      setLost(true);
      await reconnect(true);
      for (let i = 0; i < 20 && lost; i++) await new Promise((r) => setTimeout(r, 200));   // (until it answers)
    }
    function setLost(on) {
      if (!!lost === on) return;
      lost = on ? Date.now() : 0;
      draw(); subs.forEach((f) => f(st));
    }
    function start(screen, state, arm = false) {
      if (sc?.id === screen.id && (es || sc.chromecast)) { if (!arm) armed = false; return; }
      armed = arm;
      sc = { id: screen.id, name: screen.name, ...(screen.chromecast ? { chromecast: true } : {}) }; st = state || {}; tx = screen.text || null;
      if (!sc.chromecast) store.set(K.cast, sc);   // (a Chromecast session can't be picked up again after a restart)
      listen(); draw();
    }
    // leave: the phone lets go, and what's on keeps playing there (the screen carries on by itself)
    function end(leave = false) {
      if (sc?.chromecast) leave ? chrome.leave() : chrome.stop();
      es?.close(); es = null; sc = null; st = {}; armed = false; lost = 0; clearTimeout(retryT);
      if (tx) setText(null);
      store.del(K.cast);
      draw(); subs.forEach((f) => f(null));
      $("#top-cast")?.classList.remove("on");
    }
    // after a reload or the app reopening: still casting there?
    async function resume() {
      const saved = store.get(K.cast, null);
      if (!saved?.id || sc) return;
      try {
        const found = (await api(P)).screens.find((x) => x.id === saved.id);
        if (found) start(found, found.state || {}); else store.del(K.cast);
      } catch { /* offline: next time */ }
    }
    const cmd = (body) => sc && Promise.resolve(sc.chromecast ? chrome.cmd(body) : screenCmd(sc, body)).catch((e) => toast(e.message));
    // what the Chromecast says (the page's own runner): shown like a screen's state
    function push(next) { if (sc?.chromecast) { st = next; draw(); subs.forEach((f) => f(st)); } }
    $("#cast-open").onclick = () => { if (sc) location.hash = `#/remote/${enc(sc.id)}`; };
    $("#cast-play").onclick = () => { st.playing = !st.playing; draw(); cmd({ cmd: st.playing ? "resume" : "pause" }); };
    $("#cast-stop").onclick = async () => { await cmd({ cmd: "stop" }); end(); };
    window.addEventListener("hashchange", draw);
    // the phone woke up or came back to the app: still in touch with the screen?
    document.addEventListener("visibilitychange", () => { if (!document.hidden && sc) { if (!es || es.readyState === EventSource.CLOSED) reconnect(); else hello(); } });
    return { start, end, resume, cmd, draw, refresh, hello, push, get lost() { return !!lost; }, get screen() { return sc; }, get state() { return st; },
      on: (f) => { subs.add(f); return () => subs.delete(f); },
      get text() { return tx; }, onText: (f) => { tsubs.add(f); return () => tsubs.delete(f); } };
  })();

  // ----------------------------------------------------------------- the remote page: what both share
  // The page draws its own controls (songs and videos differ); this wires the ones they have in common:
  // play/pause, next, volume, the seek bar, Reconnect, Stop casting, Leave it playing, Continue here.
  //   ctx: {sc, get st(), set st(v), draw(), fmtTime, here(): Continue here}
  let remoteOff = null;
  function wireRemote(ctx) {
    const { sc } = ctx, cmd = Cast.cmd, $r = (id) => $(`#r-${id}`);
    let dragging = false;
    remoteOff?.();
    remoteOff = Cast.on((s) => { if (!$r("title")) return remoteOff?.(); if (s) { ctx.st = s; ctx.draw(); } });
    Cast.hello();
    const on = (id, fn) => { const el = $r(id); if (el) el.onclick = fn; };
    on("play", () => { ctx.st.playing = !ctx.st.playing; ctx.draw(); cmd({ cmd: ctx.st.playing ? "resume" : "pause" }); });
    on("next", () => cmd({ cmd: "next" }));
    on("voldn", () => cmd({ cmd: "volume", by: -10 }));
    on("volup", () => cmd({ cmd: "volume", by: 10 }));
    on("sync", async () => { await Cast.refresh(); ctx.draw(); toast(Cast.lost ? `Can't reach ${sc.name} yet: still trying` : `Back in touch with ${sc.name}`); });
    on("stop", async () => { await cmd({ cmd: "stop" }); Cast.end(); history.back(); });
    on("leave", () => { Cast.end(true); history.back(); toast(`Disconnected: it keeps playing on ${sc.name}`, 4000); });
    // (beforeHere: what the app wants from the screen before it stops, e.g. music's whole queue from the server)
    on("here", async () => {
      const at = Math.floor(ctx.st.pos || 0), it = itemOf(ctx.st);
      let kept = null;
      try { kept = (await ctx.beforeHere?.(it)) || null; } catch { /* without it: as before */ }
      await cmd({ cmd: "stop" }); Cast.end(); await ctx.here(it, at, kept);
    });
    const seek = $r("seek");
    if (seek) {
      seek.oninput = () => { dragging = true; $r("pos").textContent = ctx.fmtTime(+seek.value); };
      seek.onchange = () => { dragging = false; cmd({ cmd: "seek", at: +seek.value }); };
    }
    return { get dragging() { return dragging; } };
  }

  // leaving the remote page: stop listening for it (the bar keeps listening while casting)
  const leaveRemote = () => { remoteOff?.(); remoteOff = null; };

  return { Screen, Cast, screenCmd, chooseOne, pickScreen, takeOver, castFirst, wireRemote, leaveRemote };
};
