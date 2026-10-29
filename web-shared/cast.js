"use strict";
// Casting to a Chromecast, in the Android apps. Both pages use this (web-shared/: one copy for Encore and Encore TV). The
// app does the casting itself (Google's Cast framework, window.Encore*.cast*); this is the page's line
// to it. The pages decide what to play (a signed link from /api/cast/link) and show the controls.
//   CastBackend.available()   is this the app, with casting?
//   CastBackend.start()       the app's device chooser (the session arrives as an event)
//   CastBackend.end()         stop casting (the Chromecast stops too)
//   CastBackend.load({url, mime, title, artist, album, image, duration, start, autoplay, video})
//   CastBackend.queueAdd({...as load}) / captions(trackId|0) / queueable()   (the TV app: its own queue, and subtitles)
//   CastBackend.play() / pause() / seek(seconds) / volume(0..1)
//   CastBackend.on(fn)        fn({type: "session", name|null}) and
//                             fn({type: "state", state: playing|paused|buffering|idle, time, duration, ended, volume})
// Browsers aren't offered casting here (Chrome has its own: its menu → Cast), so no Google script is
// loaded into the page.
window.CastBackend = (() => {
  const bridge = () => window.EncoreAndroid || window.EncoreTVAndroid || window.GizzAndroid;
  const ok = () => typeof bridge()?.castStart === "function";
  const listeners = new Set();
  let name = null;
  window.__castNative = (json) => {   // from the app
    let m; try { m = JSON.parse(json); } catch { return; }
    if (m.type === "session") name = m.name || null;
    listeners.forEach((f) => { try { f(m); } catch (e) { console.error(e); } });
  };
  return {
    available: () => ok() && !!bridge().castAvailable?.(),
    get name() { return name; },
    on(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    async start() { bridge().castStart(); },
    async end() { bridge().castEnd(); },
    async leave() { (bridge().castLeave || bridge().castEnd).call(bridge()); },   // let go, the Chromecast keeps playing (older apps: stops it)
    async load(o) { bridge().castLoad(JSON.stringify(o)); },
    queueAdd(o) { bridge().castQueueAdd?.(JSON.stringify(o)); },       // one more on the end of the Chromecast's own queue
    captions(id) { bridge().castCaptions?.(id | 0); },                 // a track id from the link's captions; 0: none
    queueable: () => typeof bridge()?.castQueueAdd === "function",
    play() { bridge().castPlay(); },
    pause() { bridge().castPause(); },
    seek(s) { bridge().castSeek(Math.round(s * 1000)); },
    volume(v) { bridge().castVolume(v); },
  };
})();
