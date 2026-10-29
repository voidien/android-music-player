"use strict";
// Passkeys: sign in with a fingerprint, face or PIN instead of a password (WebAuthn).
// Every page uses this (web-shared/: one copy for Encore, Encore TV and Gizz Tapes; the sign-in key is per <html data-app>). Each call is given the page's `api`.
// In the Android apps the system's passkey sheet is asked through the app (window.Encore*Android / GizzAndroid .passkey*)
// when the web view can't do it itself.
window.Passkey = (() => {
  const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const unb64u = (s) => Uint8Array.from(atob(String(s).replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0)).buffer;
  const bridge = () => window.EncoreAndroid || window.EncoreTVAndroid || window.GizzAndroid;
  const nativeOnly = () => typeof bridge()?.passkeyCreate === "function";   // (a web view can't ask for a passkey itself)
  const supported = () => !!(window.PublicKeyCredential && navigator.credentials) || typeof bridge()?.passkeyCreate === "function";

  // the app's passkey sheet: the app answers by calling window.__passkeyDone(id, json)
  const waiting = new Map();
  window.__passkeyDone = (id, json) => { const f = waiting.get(id); waiting.delete(id); f?.(JSON.parse(json)); };
  const viaApp = (method, options) => new Promise((resolve, reject) => {
    const id = Math.random().toString(36).slice(2);
    waiting.set(id, (r) => (r.error ? reject(new Error(r.error)) : resolve(r.response)));
    try { bridge()[method](id, JSON.stringify(options)); } catch (e) { waiting.delete(id); reject(e); }
  });

  const fail = (e) => {
    if (e?.name === "NotAllowedError" || e?.name === "AbortError") return new Error("Cancelled");
    if (e?.name === "InvalidStateError") return new Error("This device already has a passkey here");
    return e instanceof Error ? e : new Error(String(e));
  };

  async function register(api, name) {
    const o = await api("/api/passkey/register/options", { method: "POST", body: {} });
    let response;
    try {
      if (nativeOnly()) response = await viaApp("passkeyCreate", o);
      else {
        const cred = await navigator.credentials.create({ publicKey: {
          challenge: unb64u(o.challenge), rp: o.rp, user: { ...o.user, id: unb64u(o.user.id) },
          pubKeyCredParams: o.pubKeyCredParams, authenticatorSelection: o.authenticatorSelection, attestation: o.attestation, timeout: o.timeout,
          excludeCredentials: (o.excludeCredentials || []).map((c) => ({ ...c, id: unb64u(c.id) })) } });
        response = { id: cred.id, clientDataJSON: b64u(cred.response.clientDataJSON), attestationObject: b64u(cred.response.attestationObject) };
      }
    } catch (e) { throw fail(e); }
    return api("/api/passkey/register/finish", { method: "POST", body: { challenge: o.challenge, response, name: name || o.name } });
  }

  async function signIn(api) {
    const o = await api("/api/passkey/login/options", { method: "POST", body: {} });
    let response;
    try {
      if (nativeOnly()) response = await viaApp("passkeyGet", o);
      else {
        const cred = await navigator.credentials.get({ publicKey: { challenge: unb64u(o.challenge), rpId: o.rpId, allowCredentials: [], userVerification: o.userVerification, timeout: o.timeout } });
        response = { id: cred.id, clientDataJSON: b64u(cred.response.clientDataJSON), authenticatorData: b64u(cred.response.authenticatorData),
          signature: b64u(cred.response.signature), userHandle: cred.response.userHandle ? b64u(cred.response.userHandle) : "" };
      }
    } catch (e) { throw fail(e); }
    return api("/api/passkey/login/finish", { method: "POST", body: { challenge: o.challenge, response } });   // -> { user }
  }

  return { supported, register, signIn,
    list: (api) => api("/api/passkeys"), remove: (api, id) => api(`/api/passkeys/${id}`, { method: "DELETE" }) };
})();

// A lock for the website on this device (browsers; the Android apps have their own app lock): the page
// is covered until you unlock it with your passkey (fingerprint, face or screen lock), when it opens and
// when you come back to it after a few minutes away. It's a screen lock for someone picking up the device,
// not a security boundary against someone with the browser's developer tools.
window.SiteLock = (() => {
  const KEY = (document.documentElement.dataset.app || "encore") + ".siteLock", AWAY = 5 * 60 * 1000;
  const bridge = () => window.EncoreAndroid || window.EncoreTVAndroid || window.GizzAndroid;
  const supported = () => !bridge() && !!window.Passkey?.supported();
  const get = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };
  const set = (on) => { try { on ? localStorage.setItem(KEY, "1") : localStorage.removeItem(KEY); } catch { /* private window */ } };
  let el = null, away = 0, apiFn = null, watching = false;

  function show() {
    if (el || !apiFn) return;
    el = document.createElement("div");
    el.className = "site-lock"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Locked");
    el.innerHTML = '<div class="site-lock-box"><h1>Locked</h1><p class="muted">Unlock with your fingerprint, face or screen lock.</p>' +
      '<button class="btn accent" type="button" id="site-unlock">Unlock</button><div class="err" id="site-lock-err" role="alert"></div></div>';
    document.body.append(el);
    const btn = el.querySelector("#site-unlock");
    btn.onclick = async () => {
      btn.disabled = true; el.querySelector("#site-lock-err").textContent = "";
      try { await window.Passkey.signIn(apiFn); hide(); }
      catch (e) { el.querySelector("#site-lock-err").textContent = e.message; btn.disabled = false; }
    };
    btn.focus();
  }
  function hide() { el?.remove(); el = null; }

  return {
    supported, enabled: () => supported() && get(), set,
    // after sign-in on a page load: lock it, and again after time away
    arm(api) {
      apiFn = api;
      if (!supported() || !get()) return;
      show();
      if (watching) return;
      watching = true;
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) away = Date.now();
        else if (get() && away && Date.now() - away > AWAY) show();
      });
    },
    // Account's switch: turning it on makes you unlock once first, so a passkey that doesn't work can't lock you out
    async turnOn(api) {
      const list = (await window.Passkey.list(api)).passkeys || [];
      if (!list.length) throw new Error("Add a passkey first");
      await window.Passkey.signIn(api);
      set(true);
    },
  };
})();
