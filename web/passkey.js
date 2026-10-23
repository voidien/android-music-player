"use strict";
// Passkeys: sign in with a fingerprint, face or PIN instead of a password (WebAuthn).
// Both pages use this (web-tv/passkey.js is a copy). Each call is given the page's `api`.
// In the Android apps the system's passkey sheet is asked through the app (window.Encore*.passkey*)
// when the web view can't do it itself.
window.Passkey = (() => {
  const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const unb64u = (s) => Uint8Array.from(atob(String(s).replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0)).buffer;
  const bridge = () => window.EncoreAndroid || window.EncoreTVAndroid;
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
