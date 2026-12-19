"use strict";
// Profiles & server: the admin page both Encore pages share (Encore at #/admin, and Encore TV at #/admin): profiles,
// who gets Encore TV's Movies & shows / Anime (and their addon), server settings and keys (they used to be .env lines),
// updates, health and recent problems. Each page calls AdminKit once with what differs:
//   const Admin = AdminKit({ $, $$, esc, api, toast, state, Features, fmtBytes, view, route: () => route(), stale, loading,
//     failed, version: APP_VERSION, newVersion: () => ... });   then route "/admin" -> Admin.renderAdmin(tok)
window.AdminKit = (cfg) => {
  const { $, $$, esc, api, toast, state, Features, fmtBytes, view, stale, loading, failed } = cfg;

  function askPassword({ title, current = false }) {
    return new Promise((resolve) => {
      const d = document.createElement("dialog");
      d.className = "pw-dialog";
      d.innerHTML = `<form method="dialog" class="pw-form"><h2>${esc(title)}</h2>
        ${current ? '<label>Current password<input class="field" type="password" name="current" autocomplete="current-password" required></label>' : ""}
        <label>New password (at least 8 characters)<input class="field" type="password" name="next" autocomplete="new-password" minlength="8" required></label>
        <label>Type it again<input class="field" type="password" name="again" autocomplete="new-password" required></label>
        <p class="pw-err" role="alert" hidden></p>
        <div class="pw-actions"><button type="button" class="btn" value="cancel">Cancel</button><button class="btn primary" value="ok">Save</button></div></form>`;
      document.body.append(d);
      const f = d.querySelector("form"), err = d.querySelector(".pw-err");
      const done = (v) => { d.close(); d.remove(); resolve(v); };
      d.querySelector('[value="cancel"]').onclick = () => done(null);
      d.addEventListener("cancel", (e) => { e.preventDefault(); done(null); });   // (Escape)
      f.addEventListener("submit", (e) => {
        e.preventDefault();
        const next = f.next.value, again = f.again.value;
        const bad = next.length < 8 ? "The new password needs at least 8 characters." : next !== again ? "The two new passwords aren't the same." : "";
        if (bad) { err.textContent = bad; err.hidden = false; (next.length < 8 ? f.next : f.again).focus(); return; }
        done({ current: current ? f.current.value : undefined, next });
      });
      d.showModal();
    });
  }

  // Profiles & server → a profile's Encore TV (flags tv_addons / tv_anime): switch movies and shows / Anime on for them, lock their
  // addon so only admins change it, and set up their addon (the link is never shown again, here either)
  function tvAccess(u, tvf, extras) {
    const t = u.tv, a = t.addon || {}, links = a.links || [];   // (a profile's own links, in its order)
    const box = (k, label) => `<label class="toggle"><input type="checkbox" data-access="${k}" ${t[k] ? "checked" : ""}> ${label}</label>`;
    const has = (f) => tvf.includes(f);   // (switched on for the server)
    return `<div class="tv-access"><span class="muted small">Encore TV</span>
      ${has("tv_addons") ? box("tv_addons", "Movies &amp; shows") : ""}${has("tv_anime") ? box("tv_anime", "Anime") : ""}
      ${has("tv_addons") ? `${box("locked", "Only admins change their addon")}
      <span class="muted small tv-addon-line">${!a.configured ? "No addon yet" : links.length > 1
        ? `Addons: ${links.map((x) => `${esc(x.name || "")} <span class="mono">${esc(x.host || "")}</span>`).join(", ")} · through this server`
        : `Addon: ${esc(a.name || "")} <span class="mono">${esc(a.host || "")}</span> · through this server`}</span>
      <button class="btn small" data-act="tv-addon">${a.configured ? "Add or change addon…" : "Set up addon…"}</button>
      ${links.length > 1 ? links.map((x) => `<button class="btn small" data-act="tv-link-remove" data-lid="${x.id}">Remove ${esc(x.name || "addon")}</button>`).join("") : ""}
      ${a.configured ? `<button class="btn small" data-act="tv-addon-remove">${links.length > 1 ? "Remove all addons" : "Remove addon"}</button>` : ""}
      <form class="row-form tv-addon-form" hidden autocomplete="off">
        <input class="field" name="url" type="url" inputmode="url" placeholder="${a.configured ? "Another addon's install link" : "AIOStreams install link …/manifest.json"}" required>
        ${a.configured ? `<select class="field" name="how" aria-label="Add or replace"><option value="add">Add beside ${links.length > 1 ? "theirs" : "their addon"}</option><option value="replace">In place of ${links.length > 1 ? "all of theirs" : "their addon"}</option></select>` : ""}
        <button class="btn accent small">Save</button><div class="err" role="alert"></div></form>
      ${extras?.length ? `<span class="muted small">More addons:</span>${extras.map((x) => `<label class="toggle"><input type="checkbox" data-extra="${x.id}" ${(t.extras_on || []).includes(x.id) ? "checked" : ""}> ${esc(x.name)}</label>`).join("")}` : ""}` : ""}</div>`;
  }

  // Profiles & server → One addon for several profiles (the owner's hotfix, 2026-12-11): tick profiles, paste one install
  // link, and each of them gets it as their own addon (POST /api/admin/tv/addon/several; the link is read once)
  function severalAddon(users) {
    const rows = users.filter((u) => u.tv);
    if (rows.length < 2) return "";
    return `<h2>One addon for several profiles</h2>
      <form class="panel" id="addon-several" autocomplete="off">
        <p class="muted small">Tick the profiles, paste the addon's install link, and say whether it replaces their own addons or joins them. The link is never shown again.</p>
        <div class="several-who">${rows.map((u) => `<label class="toggle"><input type="checkbox" name="who" value="${u.id}"> ${esc(u.username)}
          <span class="muted small">${u.tv.addon?.configured ? esc((u.tv.addon.links || []).length > 1 ? u.tv.addon.links.map((x) => x.name).join(", ") : u.tv.addon.name || "has an addon") : "no addon yet"}</span></label>`).join("")}
          <button type="button" class="btn small" id="several-all">Tick all</button></div>
        <div class="several-how" role="radiogroup" aria-label="Replace or add">
          <label class="toggle"><input type="radio" name="how" value="replace"> Replace their addons with this one</label>
          <label class="toggle"><input type="radio" name="how" value="add"> Add this one beside theirs</label></div>
        <div class="row-form">
          <input class="field" name="url" type="url" inputmode="url" placeholder="AIOStreams install link …/manifest.json" required>
          <button class="btn accent small">Set for the ticked profiles</button></div>
        <div class="err" role="alert"></div>
      </form>`;
  }

  function wireSeveral() {
    const f = $("#addon-several"); if (!f) return;
    $("#several-all").onclick = () => { const all = [...f.querySelectorAll('input[name="who"]')]; const on = !all.every((c) => c.checked); all.forEach((c) => { c.checked = on; }); };
    f.onsubmit = async (e) => {
      e.preventDefault();
      const who = [...f.querySelectorAll('input[name="who"]:checked')].map((c) => +c.value), url = f.url.value.trim(), err = f.querySelector(".err");
      if (!who.length) { err.textContent = "Tick at least one profile"; return; }
      if (!url) { err.textContent = "Paste the addon's install link"; return; }
      const how = f.querySelector('input[name="how"]:checked')?.value;
      if (!how) { err.textContent = "Say whether it replaces their addons or joins them"; return; }
      const n = `${who.length} profile${who.length === 1 ? "" : "s"}`;
      if (!confirm(how === "add" ? `Add this addon for ${n}, beside the ones each of them has?` : `Set this addon for ${n}? It replaces every addon of their own each of them has now.`)) return;
      err.textContent = "";
      f.querySelector("button.accent").disabled = true;
      try {
        const r = await api("/api/admin/tv/addon/several", { method: "POST", body: { users: who, url, mode: how }, timeout: 60000 });
        toast(`Addon ${how === "add" ? "added" : "set"} for ${r.set} profile${r.set === 1 ? "" : "s"}`); cfg.route();
      } catch (er) { err.textContent = er.message; f.querySelector("button.accent").disabled = false; }
    };
  }

  // Profiles & server → Addons for movies & shows (the owner's picks, 2026-11-06): addons an admin adds for everyone, a
  // Stremio addon by its link or one of Encore's own (its form from the server), each switched on per profile
  function addonsSection(ad) {
    const ago = (t) => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : new Date(t * 1000).toLocaleDateString(); };
    const health = (x) => x.problem ? `<span class="err">⚠ ${esc(x.problem)}</span>`
      : x.failing_since ? `<span class="err">⚠ Not answering since ${new Date(x.failing_since * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}${x.error ? `: ${esc(x.error)}` : ""}</span>`
      : x.ok ? `Answered ${ago(x.ok)}` : "Not asked since the server started";
    // (a field for some sources only: shown when the select named in f.by is one of f.for; "free" stands for any "free:…")
    const only = (f) => (f.for ? ` data-by="s_${esc(f.by)}" data-for="${esc(f.for.join(" "))}"` : "");
    const field = (f) => f.type === "select" ? `<label class="set-row"${only(f)}><span>${esc(f.label)}${f.help ? `<br><span class="muted small">${esc(f.help)}</span>` : ""}</span>
        <span class="set-field"><select class="field" name="s_${esc(f.name)}">${(f.options || []).map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("")}</select></span></label>`
      : `<label class="set-row"${only(f)}><span>${esc(f.label)}${f.help ? `<br><span class="muted small">${esc(f.help)}</span>` : ""}</span>
        <span class="set-field">${f.type === "textarea" ? `<textarea class="field" name="s_${esc(f.name)}" rows="3" placeholder="${esc(f.placeholder || "")}" spellcheck="false"></textarea>`
          : `<input class="field" name="s_${esc(f.name)}" type="${f.type === "password" ? "password" : f.type === "url" ? "url" : "text"}" placeholder="${esc(f.placeholder || "")}" autocomplete="${f.type === "password" ? "new-password" : "off"}" spellcheck="false">`}</span></label>`;
    const forms = ad.kinds.map((k) => `<div class="addon-kind" data-kind="${esc(k.kind)}" ${k.kind === "stremio" ? "" : "hidden"}>
        <p class="muted small">${esc(k.about)}</p>${k.kind === "stremio" ? field({ name: "url", label: "Its link", type: "url", placeholder: "https://…/manifest.json" }) : (k.form || []).map(field).join("")}</div>`).join("");
    return `<h2>Addons for movies &amp; shows</h2>
      <p class="muted small">For everyone on this server, beside each profile's own addon (its AIOStreams). Off for every profile until it's switched on: on the profile's Account page, or here.
        Their rows, versions and subtitles join the profile's own; everything still plays through this server. Addons by other people are only ever Stremio addons, reached by their link.</p>
      <div class="panel" id="addons-panel">
        ${ad.addons.map((x, i) => `<div class="user-row" data-aid="${x.id}">
          <div><b>${esc(x.name)}</b> <span class="muted small">${x.kind === "stremio" ? `Stremio addon <span class="mono">${esc(x.host || "")}</span>` : "Encore's own"}${x.brings ? ` · ${esc(x.brings)}` : ""}</span>
            <div class="muted small">${health(x)}</div>${x.status ? liveStatus(x) : ""}
            <div class="muted small">${x.on.length ? `On for ${esc(x.on.join(", "))}` : "Off for everyone"}</div></div>
          <div class="actions" style="margin:0">
            <button class="btn small" data-aact="up" ${i ? "" : "disabled"} aria-label="Move up">↑</button><button class="btn small" data-aact="down" ${i < ad.addons.length - 1 ? "" : "disabled"} aria-label="Move down">↓</button>
            <button class="btn small" data-aact="rename">Rename</button>
            ${x.kind === "iptv" ? '<button class="btn small" data-aact="reread">Read again</button><button class="btn small" data-aact="kidsgroups">Kids\' groups…</button>' : ""}
            <button class="btn small" data-aact="on">On for everyone</button><button class="btn small" data-aact="off">Off for everyone</button>
            <button class="btn small danger" data-aact="remove">Remove</button></div></div>`).join("") || '<p class="muted small">None yet.</p>'}
        <form id="addon-add" autocomplete="off"><h3>Add an addon</h3>
          <label class="set-row"><span>Kind</span><span class="set-field"><select class="field" name="kind">${ad.kinds.map((k) => `<option value="${esc(k.kind)}">${esc(k.name)}</option>`).join("")}</select></span></label>
          ${forms}
          <label class="set-row"><span>Its name here <span class="muted small">(empty: its own)</span></span><span class="set-field"><input class="field" name="name" maxlength="60" autocomplete="off"></span></label>
          <label class="toggle"><input type="checkbox" name="everyone"> On for every profile (not kids profiles)</label>
          <div class="actions"><button class="btn accent small">Add</button><span class="err" role="alert"></span></div></form></div>`;
  }

  // Live TV (livetv.py): its channels, the ones that don't play, its guide, what's on now
  function liveStatus(x) {
    const t = x.status, st = x.settings || {};
    const parts = [`${t.channels} channel${t.channels === 1 ? "" : "s"}${t.hidden ? `, ${t.hidden} not playing (hidden)` : ""}`, t.reading ? "reading its guides…" : t.guide ? (t.guided != null ? `a guide for ${t.guided}` : "with a guide") : "no guide",
      st.source ? `${esc(st.source)}${st.host ? ` <span class="mono">${esc(st.host)}</span>` : ""}` : "", st.allowed ? `${st.allowed} at once` : "",
      `kids profiles see ${st.kids_groups?.length ? esc(st.kids_groups.join(", ")) : "nothing"}`, t.playing.length ? `on now: ${esc(t.playing.join(", "))}` : ""].filter(Boolean);
    return `<div class="muted small">${parts.join(" · ")}</div>${t.error || t.guide_error ? `<div class="err small">⚠ ${esc(t.error || `Guide: ${t.guide_error}`)}</div>` : ""}${liveCoverage(t.coverage)}`;
  }
  // its guide coverage (livetv.Source.coverage): the channels that play with programmes, by country, each guide the last
  // read went through (when, how many channels it gave, or why not), and the channels with none
  function liveCoverage(c) {
    if (!c?.channels) return "";
    const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
    const n = (k, one) => `${k} ${one}${k === 1 ? "" : "s"}`;
    const byCountry = c.countries.length > 1 || c.countries[0]?.country
      ? `<div><b>By country:</b> ${c.countries.map((x) => `${esc(x.country ? x.country.toUpperCase() : "no country")} ${x.guided} of ${x.channels}`).join(" · ")}</div>` : "";
    const guides = c.guides.length ? c.guides.map((g) => `<span class="mono">${esc(g.name)}</span>: ${g.error ? `<span class="err">⚠ ${esc(g.error)}</span>`
      : g.at ? `${n(g.found, "channel")}` : "not needed"}`).join(" · ") : "none read yet";
    return `<details class="lt-cover small"><summary>Guide coverage: ${c.guided} of ${n(c.channels, "channel")} have programmes (${Math.round(100 * c.guided / c.channels)}%)</summary>
      ${byCountry}<div><b>Guides${c.read ? `, read ${esc(when(c.read))}` : ""}:</b> ${guides}</div>
      ${c.missing_count ? `<div><b>No programmes (${c.missing_count}):</b> ${c.missing.map((m) => esc(m.name)).join(", ")}${c.missing_count > c.missing.length ? ", …" : ""}</div>` : ""}
      ${c.picks?.length ? `<div class="lt-picks"><b>Picked by hand (${c.picks.length}):</b> ${c.picks.map((p) => `<span class="lt-pick">${esc(p.channel)} → ${p.name ? `${esc(p.name)} <span class="mono">${esc(p.guide || "")}</span>` : "no guide"}${p.by ? ` (${esc(p.by)})` : ""}
        <button class="btn small" data-aact="unpick" data-key="${esc(p.key)}" title="Back to the guide found by itself">Undo</button></span>`).join(" ")}</div>` : ""}</details>`;
  }

  function wireAddons(ad) {
    const box = $("#addons-panel"); if (!box) return;
    const f = $("#addon-add");
    const showKind = () => f.querySelectorAll(".addon-kind").forEach((k) => { k.hidden = k.dataset.kind !== f.kind.value; });
    const showFor = (part) => part.querySelectorAll("[data-for]").forEach((row) => {
      const v = part.querySelector(`[name="${CSS.escape(row.dataset.by)}"]`)?.value || "";
      row.hidden = !row.dataset.for.split(" ").some((x) => x === v || v.startsWith(`${x}:`));
    });
    f.kind.onchange = showKind;
    f.querySelectorAll(".addon-kind").forEach(showFor);
    f.addEventListener("change", (e) => { const part = e.target.closest(".addon-kind"); if (part && e.target.matches("select")) showFor(part); });
    f.onsubmit = async (e) => {
      e.preventDefault();
      const kind = f.kind.value, part = f.querySelector(`.addon-kind[data-kind="${CSS.escape(kind)}"]`);
      const settings = {};
      part.querySelectorAll("[name^='s_']").forEach((i) => { if (!i.closest("[hidden]")) settings[i.name.slice(2)] = i.value; });   // (not the other sources' fields)
      const body = { kind, name: f.elements.namedItem("name").value.trim(), everyone: f.everyone.checked,   // (f.name: the form's own name)
        ...(kind === "stremio" ? { url: (settings.url || "").trim() } : { settings }) };
      f.querySelector(".err").textContent = "";
      f.querySelector("button.accent").disabled = true;
      try { await api("/api/admin/tv/addons", { method: "POST", body, timeout: 60000 }); toast("Added"); cfg.route(); }
      catch (er) { f.querySelector(".err").textContent = er.message; f.querySelector("button.accent").disabled = false; }
    };
    box.onclick = async (e) => {
      const b = e.target.closest("[data-aact]"); if (!b) return;
      const aid = +b.closest("[data-aid]").dataset.aid, x = ad.addons.find((y) => y.id === aid);
      try {
        const act = b.dataset.aact, url = `/api/admin/tv/addons/${aid}`;
        if (act === "up" || act === "down") await api(url, { method: "POST", body: { move: act === "up" ? -1 : 1 } });
        else if (act === "rename") { const n = prompt("Its name here", x.name); if (!n?.trim()) return; await api(url, { method: "POST", body: { name: n.trim() } }); }
        else if (act === "on" || act === "off") await api(url, { method: "POST", body: { everyone: act === "on" } });
        else if (act === "reread") { b.disabled = true; await api(`/api/admin/livetv/${aid}/check`, { method: "POST", timeout: 180000 }); }
        else if (act === "unpick") await api(`/api/admin/livetv/${aid}/guidepick`, { method: "POST", body: { key: b.dataset.key } });
        else if (act === "kidsgroups") {
          const g = prompt("Groups kids profiles see (separated by commas; empty: none)", (x.settings?.kids_groups || []).join(", "));
          if (g == null) return;
          await api(url, { method: "POST", body: { settings: { kids_groups: g } }, timeout: 120000 });
        }
        else if (act === "remove") { if (!confirm(`Remove ${x.name} for everyone? Where people stopped in its titles is kept.`)) return; await api(url, { method: "DELETE" }); }
        toast("Saved"); cfg.route();
      } catch (er) { toast(er.message); }
    };
  }

  // Profiles & server → Server settings: new features, and the keys and addresses Encore TV's movies and shows / Anime use
  // (they used to be .env lines). Keys are never shown again: "set, ends in …", Replace, Clear, Test.
  function serverSettings(c) {
    const v = c.settings;
    const secret = (k, label, help) => `<label class="set-row"><span>${label}${help ? `<br><span class="muted small">${help}</span>` : ""}</span>
      <span class="set-field"><input class="field" type="password" name="${k}" autocomplete="new-password" placeholder="${v[k].set ? `Set${v[k].ends ? ` · ends in ${esc(v[k].ends)}` : ""} (type to replace)` : "Not set"}">
      ${v[k].set ? `<button type="button" class="btn small" data-clear="${k}">Clear</button>` : ""}</span></label>`;
    // fill: a suggestion put in the box while nothing is saved (Save keeps it), unlike a placeholder
    const text = (k, label, help, ph = "", fill = "") => `<label class="set-row"><span>${label}${help ? `<br><span class="muted small">${help}</span>` : ""}</span>
      <span class="set-field"><input class="field" name="${k}" value="${esc(Array.isArray(v[k]) ? v[k].join(", ") : v[k] || fill)}" placeholder="${esc(ph)}" autocomplete="off" spellcheck="false"></span></label>`;
    const group = (id, title, intro, body, test) => `<form class="panel set-group" id="set-${id}" autocomplete="off"><h3>${title}</h3>${intro ? `<p class="muted small">${intro}</p>` : ""}${body}
      <div class="actions"><button class="btn accent small">Save</button>${test ? `<button type="button" class="btn small" data-test="${test}">Test</button>` : ""}<span class="muted small set-msg" role="status"></span></div></form>`;
    return `<h2>Server settings</h2>
      <div class="panel" id="set-features"><h3>New features</h3><p class="muted small">Off until switched on here. Movies &amp; shows and Anime are then switched on per profile above.</p>
        ${c.features.map((f) => `<label class="set-row"><span>${esc(f.name)}<br><span class="muted small">${esc(f.description)}</span></span>
          <input type="checkbox" data-feature="${f.id}" ${v.features.includes(f.id) ? "checked" : ""}></label>`).join("")}</div>
      ${group("addons", "Movies &amp; shows: addresses", "Which addresses Encore TV may reach for each profile's addon.",
        text("addon_hosts", "Addons on your network", "Your AIOStreams if it's on the home network or plain http: host:port, comma-separated (e.g. 192.168.1.10:3000). Public https addons need nothing here.", "192.168.1.10:3000") +
        text("addon_img_hosts", "Where posters may come from", "Besides the usual ones (Stremio's, TMDB's, IMDb's, AniList's, Kitsu's, fanart.tv): domains, comma-separated.") +
        text("addon_meta_url", "Details for titles your addon has none for", "Stremio's Cinemeta; empty: none.", "https://v3-cinemeta.strem.io") +
        text("opensubtitles_url", "English subtitles from OpenSubtitles", "Its free Stremio addon, for movies and shows (by IMDb id); empty: none.", "https://opensubtitles-v3.strem.io"))}
      ${group("tmdb", "Discover and For you: TMDB", 'A free key from themoviedb.org → Settings → API (the API key, or the longer read access token).',
        secret("tmdb_key", "TMDB key") + text("tmdb_region", "Country", `Whose streaming services Discover shows (two letters; empty: ${esc(c.region_default)}).`, c.region_default), "tmdb")}
      ${group("trakt", "Trakt (optional)", "An app at developer.trakt.tv (a Development app is fine). Each profile then connects its own Trakt with a code (on the Account page).",
        text("trakt_client_id", "Client ID") + secret("trakt_client_secret", "Client secret", "Only for an older app that has one: new Trakt apps (PKCE) have none, leave it empty.") +
        text("trakt_redirect_url", "Redirect URI", "The same as in the Trakt app's Redirect URIs box. Trakt's Development apps take localhost only, which is fine: Encore signs in with a code, so nothing opens it. (A Development app: only you and the Trakt accounts you add to it can connect.) An older app set to urn:ietf:wg:oauth:2.0:oob: leave this empty.",
          "urn:ietf:wg:oauth:2.0:oob", c.trakt_redirect_suggestion), "trakt")}
      ${group("anilist", "AniList (optional)", "An app at anilist.co/settings/developer. Its redirect URL must be exactly the address below. Each profile then connects its own AniList from a phone.",
        text("anilist_client_id", "Client ID") + secret("anilist_client_secret", "Client secret") +
        text("anilist_redirect_url", "Redirect URL", "Encore TV's address as your phone reaches it, then /al/done: the same in the AniList app's Redirect URL box. Filled in with this site's address; Save to keep it.",
          "", c.anilist_redirect_suggestion), "anilist")}
      ${group("zilean", "Zilean (optional)", "Your own Zilean (DMM's hashlists, the search AIOStreams asks for cached torrents), measured against the public one on Server stats until it answers the same.",
        text("zilean_url", "Your Zilean", "Its address as this server reaches it, e.g. http://iota:8181. Empty: not measured.", "http://iota:8181") +
        text("zilean_public_url", "The public one", "What it's measured against; empty: none.", "https://zileanfortheweebs.midnightignite.me"))}
      ${group("push", "Push to phones (optional)", "Your own ntfy, so Get it ready shows on each phone of the profile as it happens, wherever it was asked. Encore posts there as an ntfy account that may only write to up* topics; each phone needs the ntfy app with this server as its default. Test sends a nudge to your own phones.",
        text("push_url", "Your ntfy", "Its address as this server reaches it, the same one the phones' ntfy app uses.", "https://ntfy.example.ts.net") +
        secret("push_token", "Its token", "Of the account Encore posts as (ntfy token add …): write-only to up*."), "push")}
      ${group("proxy", "Your own reverse proxy (optional)", "Caddy (or another proxy) on your own server in front of Encore, e.g. a VPS reaching it over Tailscale: docs/bandwidth.md. Without this, everyone coming through it looks like one visitor (sign-in lockouts, Bandwidth).",
        text("trusted_proxies", "Its address", "As Encore sees it: the VPS's Tailscale address (100.x.y.z), comma-separated if more than one.", "100.101.102.103"))}`;
  }
  function wireServerSettings() {
    const save = async (body, msg) => {
      try {
        await api("/api/admin/settings", { method: "POST", body });
        if (body.features) Features.set((await api("/api/auth/state")).features);   // (this page's switched-on features too)
        toast("Saved"); cfg.route();
      }
      catch (er) { if (msg) msg.textContent = er.message; else toast(er.message); return false; }
      return true;
    };
    $("#set-features").onchange = (e) => {
      if (!e.target.dataset.feature) return;
      save({ features: $$("#set-features [data-feature]").filter((x) => x.checked).map((x) => x.dataset.feature) });
    };
    $$(".set-group").forEach((f) => {
      f.onsubmit = (e) => {
        e.preventDefault();
        const body = {};
        for (const i of f.querySelectorAll("input[name]")) if (i.type !== "password" || i.value.trim()) body[i.name] = i.value.trim();
        if (Object.keys(body).length) save(body, f.querySelector(".set-msg"));
      };
      f.onclick = async (e) => {
        const c = e.target.closest("[data-clear]"), t = e.target.closest("[data-test]");
        if (c && confirm("Clear this key? What uses it stops until a new one is set.")) save({ [c.dataset.clear]: "" }, f.querySelector(".set-msg"));
        if (t) {
          const m = f.querySelector(".set-msg"); m.textContent = "Testing…";
          try { const r = await api("/api/admin/settings/test", { method: "POST", body: { service: t.dataset.test }, timeout: 30000 }); m.textContent = (r.ok ? "✓ " : "✗ ") + r.message; }
          catch (er) { m.textContent = er.message; }
        }
      };
    });
  }

  // Bandwidth: what goes through Encore (every relayed stream and speed test), redrawn every 3 s while it's on screen
  const BW_PATH = { home: "Home network", tailscale: "Tailscale", funnel: "Funnel", internet: "Internet", local: "This server", proxy: "Your proxy" };
  const BW_KIND = { song: "Song", video: "YouTube video", movie: "Movie", series: "Episode", test: "Speed test" };
  const ago = (t) => { const s = Math.max(0, Math.round(Date.now() / 1000 - t)); return s < 60 ? `${s} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`; };
  const len = (s) => (s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
  const PROXIED = { tailscale: 1, funnel: 1 };
  function bwRow(x, live) {
    const what = `${esc(BW_KIND[x.kind] || x.kind)}${x.what ? ` <span class="muted mono">${esc(x.what)}</span>` : ""}`;
    // (short bursts, and anything handed to Tailscale on this machine, measure the hand-over, not the arrival)
    const speeds = [live ? `now <b>${x.now_mbps}</b>` : "", `average ${x.avg_mbps}`, x.seconds >= 10 ? `fastest ${x.best_mbps}` : ""].filter(Boolean).join(" · ") + " Mbps" +
      (PROXIED[x.path] ? ' <span class="muted">sent to Tailscale</span>' : "");
    const src = x.kind === "test" || x.seconds < 5 ? "" : ` · <span class="${x.source_wait >= 0.6 ? "warn" : ""}">waited on the source ${Math.round(x.source_wait * 100)}%</span>`;
    // (the source stopped sending for STREAM_QUIET s, or dropped the connection: the server asked again from that byte)
    const hiccups = [x.quiet ? `went quiet ${x.quiet}×` : "", x.dropped ? `dropped ${x.dropped}×` : ""].filter(Boolean).join(", ");
    const trouble = hiccups ? `<br><span class="warn">the source ${hiccups} (asked again from that spot)</span>` : "";
    return `<div class="bw-row"><div><b>${esc(x.user)}</b> <span class="muted small">${esc(x.device)}</span> <span class="pill bw-${esc(x.path)}">${esc(BW_PATH[x.path] || x.path)}</span><br><span class="small">${what}</span></div>
      <div class="small bw-nums">${speeds}${src}${trouble}<br><span class="muted">${fmtBytes(x.bytes)} in ${len(x.seconds)}${live ? "" : ` · ${ago(x.last)}${x.requests > 1 ? ` · ${x.requests} requests` : ""}`}</span></div></div>`;
  }
  // Tailscale's own counters: how much it sends directly and how much through its relays (slower, and it varies)
  const TS_NAME = { "encore-tv": "Encore TV's name (its videos)", encore: "Encore's name (music)" };
  function tsPanel(list) {
    if (!list?.length) return "";
    const row = (t) => {
      const name = `<b>${esc(TS_NAME[t.name] || t.name)}</b>`;
      if (!t.available) return `<div class="bw-row"><div>${name}<br><span class="muted small">Its numbers aren't on: they come with Encore's docker-compose.yml from 0.2.85 (an update restarts Tailscale with them), or TS_ENABLE_METRICS is off.</span></div></div>`;
      const since = t.since_direct + t.since_own_relay + t.since_relayed, share = since ? Math.round(100 * t.since_relayed / since) : 0;
      const now = t.now_direct_mbps == null ? '<span class="muted">measuring…</span>'
        : `now: direct <b>${t.now_direct_mbps}</b>${t.since_own_relay || t.now_own_relay_mbps ? ` · your relay <b>${t.now_own_relay_mbps}</b>` : ""} · Tailscale's relays <b class="${t.now_relayed_mbps >= 1 ? "warn" : ""}">${t.now_relayed_mbps}</b> Mbps`;
      return `<div class="bw-row"><div>${name}<br><span class="small">${now}</span></div>
        <div class="small bw-nums"><span class="${share >= 30 ? "warn" : ""}">${share}% through Tailscale's relays</span>${t.since_own_relay ? `<br>${Math.round(100 * t.since_own_relay / since)}% through your relay` : ""}<br><span class="muted">of ${fmtBytes(since)} since the server started</span></div></div>`;
    };
    return `<div class="panel"><h3>Tailscale: direct or relayed</h3>${list.map(row).join("")}
      <p class="muted small">Tailscale's relays carry the traffic when a device can't reach this server directly (often away from home): slower, and their speed comes and goes. Funnel's visitors can count there too. A relay of your own (a VPS, docs/bandwidth.md) takes over from them and is fast.</p></div>`;
  }
  function bwDraw(el, b) {
    const funnel = [...b.live, ...b.recent].some((x) => x.path === "funnel" && x.kind !== "song");
    const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    const d0 = b.days.find((d) => d.day === today), week = b.days.slice(0, 7).reduce((a, d) => a + d.bytes, 0);
    el.innerHTML = `<div class="stat-row">
        <div class="stat"><span class="muted small">Now</span><b>${b.now_mbps} Mbps</b></div>
        <div class="stat"><span class="muted small">Streams now</span><b>${b.live.length}</b></div>
        <div class="stat"><span class="muted small">Today</span><b>${fmtBytes(d0?.bytes || 0)}</b></div>
        <div class="stat"><span class="muted small">Last 7 days</span><b>${fmtBytes(week)}</b></div>
      </div>
      ${funnel ? `<p class="note">Some devices come in through <b>Funnel</b> (they aren't on your tailnet): Tailscale's public relay, which has a speed limit it doesn't publish. Devices at home can use the server's home-network address instead, or the Tailscale app; each device's Account page has a speed test.</p>` : ""}
      ${tsPanel(b.tailscale)}
      <div class="panel"><h3>Speed tests</h3>${b.tests.length ? b.tests.slice(0, 10).map((t) => `<div class="bw-row"><div><b>${esc(t.user)}</b> <span class="muted small">${esc(t.device)}</span> <span class="pill bw-${esc(t.path)}">${esc(BW_PATH[t.path] || t.path)}</span></div>
        <div class="small bw-nums"><b>${t.mbps} Mbps</b><br><span class="muted">${ago(t.at)}</span></div></div>`).join("") : '<p class="muted small">None yet: each device\'s Account page has Test connection.</p>'}
        <p class="muted small">Measured on the device: what really arrived. It's the number to go by.</p></div>
      <div class="panel"><h3>Now</h3>${b.live.length ? b.live.map((x) => bwRow(x, true)).join("") : '<p class="muted small">Nothing is streaming.</p>'}</div>
      <div class="panel"><h3>Recent</h3>${b.recent.some((x) => x.kind !== "test") ? b.recent.filter((x) => x.kind !== "test").slice(0, 15).map((x) => bwRow(x, false)).join("") : '<p class="muted small">Nothing since the server started.</p>'}
        <p class="muted small">Speeds here are measured at the server. Through Tailscale or Funnel ("sent to Tailscale") they are how fast Encore handed the video to Tailscale on this machine, which holds a lot of it back and sends it on at the speed the way really allows: a YouTube video's short pieces look much faster than they arrive. The speed tests above are what arrives.</p>
        <p class="muted small">Waited on the source: the share of the time Encore waited for YouTube or your debrid service. High: the source is the slow side. Low but still buffering: it's the way to the device (see its path) or its Wi-Fi.</p></div>
      <div class="panel"><h3>Per day</h3>${b.days.length ? b.days.map((d) => `<div class="bw-row"><span><b>${esc(d.day)}</b> <span class="muted small">${Object.entries(d.paths).map(([p, n]) => `${esc(BW_PATH[p] || p)} ${fmtBytes(n)}`).join(" · ")}</span><br>
        <span class="muted small">${Object.entries(d.users).map(([u, n]) => `${esc(u)} ${fmtBytes(n)}`).join(" · ")}</span></span><b>${fmtBytes(d.bytes)}</b></div>`).join("") : '<p class="muted small">Nothing yet.</p>'}</div>`;
  }
  // Speed: how long things take (server/timings.py): the server's own work per request, each outside service it waits
  // on, and what each device saw (there and back; Play to the picture). Since the server started; Refresh to look again
  const secs = (x) => x < 1 ? `${Math.round(x * 1000)} ms` : `${x < 10 ? x.toFixed(1) : Math.round(x)} s`;
  const SPEED_ORDER = ["Server", "Your addon", "YouTube", "TMDB", "Trakt", "AniList"];
  function speedDraw(el, d) {
    const groups = [...new Set(d.kinds.map((k) => k.group))].sort((a, b) => {
      const i = (g) => (SPEED_ORDER.indexOf(g) + 1 || (g.startsWith("Device") ? 50 : 99));
      return i(a) - i(b) || a.localeCompare(b);
    });
    const nice = (k) => k.group === "Server" ? k.name.replace(/^tv_/, "").replace(/_/g, " ") : k.name;   // (a request's handler, in words)
    // one line per kind, its numbers under its name (fits a phone): how many, usually, the slow ones, the slowest, failures
    const row = (k) => `<div class="sp-row"><div class="sp-name">${esc(nice(k))}</div>
      <div class="sp-nums small"><span>${k.count}×</span><span>usually <b>${secs(k.median)}</b></span>
        <span class="${k.p90 >= d.slow_after ? "warn" : ""}">1 in 10 over ${secs(k.p90)}</span><span>slowest ${secs(k.slowest)}</span>
        ${k.errors ? `<span class="warn">${k.errors} failed</span>` : ""}</div>
      ${k.last_error ? `<div class="muted small sp-err">Last failure${k.last_error_at ? ` (${ago(k.last_error_at)})` : ""}: ${esc(k.last_error)}</div>` : ""}</div>`;
    el.innerHTML = groups.length ? `${groups.map((g) => {
      const ks = d.kinds.filter((k) => k.group === g);
      return `<div class="panel"><h3>${esc(g)}</h3>${ks.slice(0, 10).map(row).join("")}
        ${ks.length > 10 ? `<div class="sp-more" hidden>${ks.slice(10).map(row).join("")}</div><button class="btn small" data-sp-more>All ${ks.length}</button>` : ""}</div>`;
    }).join("")}
      <div class="panel"><h3>Slowest lately (${secs(d.slow_after)} or more)</h3>${d.slow.length ? d.slow.map((x) => `<div class="bw-row"><span>${esc(nice(x))} <span class="muted small">${esc(x.group)}${x.ok ? "" : " · failed"}</span></span>
        <span class="small bw-nums"><b>${secs(x.seconds)}</b><br><span class="muted">${ago(x.at)}</span></span></div>`).join("") : '<p class="muted small">None.</p>'}</div>
      <p class="muted small">Reading it: a device's time much longer than the server's for the same thing is the connection (Funnel, Tailscale's relays, Wi-Fi). A server time about as long as your addon's or YouTube's is waiting on them (your AIOStreams asks all its sources before it answers). "Play" is from pressing Play to the picture moving.</p>`
      : '<p class="muted small">Nothing timed yet: use the apps for a while, then look again.</p>';
    el.onclick = (e) => {
      const b = e.target.closest("[data-sp-more]"); if (!b) return;
      b.closest(".panel").querySelector(".sp-more").hidden = false; b.remove();
    };
  }
  async function speed(el) {
    if (!el) return;
    try { speedDraw(el, await api("/api/admin/speed")); } catch (e) { el.innerHTML = `<p class="muted small">${esc(e.message)}</p>`; }
  }

  async function bandwidth(el) {
    const tick = async () => {
      if (!el.isConnected) return;
      // (one failed read keeps the last figures, says so and tries again; it used to stop updating until the page was opened again)
      try { bwDraw(el, await api("/api/admin/bandwidth")); } catch (e) {
        if (!el.isConnected) return;
        const note = `<p class="muted small bw-stale">Couldn't update it: ${esc(e.message)}. Trying again…</p>`;
        const old = el.querySelector(".bw-stale");
        if (old) old.outerHTML = note; else if (el.querySelector(".stat-row")) el.insertAdjacentHTML("afterbegin", note); else el.innerHTML = note;
        setTimeout(tick, 10000);
        return;
      }
      setTimeout(tick, 3000);
    };
    await tick();
  }

  // Server stats (Encore TV's #/admin/stats; admins): Health, Bandwidth, Speed (with Export) and the server's own errors,
  // drawn into `el` once; Bandwidth refreshes itself every 3 s, Health and the errors every 10 s, while they're on screen
  // What went wrong (server/problems.py): the last 7 days, or the last whole week (Sunday to Saturday), by kind, each
  // kind's most first with its last message
  function wrong(box, d, which = "recent") {
    if (!box?.isConnected) return;
    const s = d[which], day = (v) => new Date(`${v}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });
    const when = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
    const chip = (k, label) => `<button class="chip ${k === which ? "active" : ""}" data-wrong="${k}">${label}</button>`;
    box.innerHTML = `<div class="chips">${chip("recent", "Last 7 days")}${chip("week", `Last week (${day(d.week.from)} – ${day(d.week.to)})`)}</div>
      <div class="panel wrong-panel">${s.total ? s.kinds.map((k) => `<details class="wrong-kind"><summary><b>${esc(k.label)}</b>: ${k.count}</summary>
        ${k.items.map((x) => `<div class="wrong-item small"><b>${esc(x.what)}</b> ×${x.count}${x.days > 1 ? ` on ${x.days} days` : ""} <span class="muted">· last ${esc(when(x.last_at))}</span>
          ${x.last ? `<div class="muted">${esc(x.last)}</div>` : ""}</div>`).join("")}${k.more ? `<div class="muted small">and ${k.more} more</div>` : ""}</details>`).join("")
        : `<p class="muted small">Nothing went wrong ${which === "week" ? "last week" : "in the last 7 days"}.</p>`}</div>`;
    box.querySelectorAll("[data-wrong]").forEach((b) => { b.onclick = () => wrong(box, d, b.dataset.wrong); });
  }

  // Addon rows (server/cathealth.py; the owner's c1, 2026-12-12: "catalog health beside scraper health"): each addon
  // row's last 7 days, the ones that fail, come back empty or are slow first; the rest folded away
  function catHealth(box, d) {
    if (!box?.isConnected) return;
    const STATE = { failing: "Failing", empty: "Empty", slow: "Slow" };
    const row = (r) => `<div class="cat-row small" data-cat-state="${esc(r.state)}"><b>${esc(r.name)}</b> <span class="muted">${esc(r.type)} · ${esc(r.addon)}</span>
      ${STATE[r.state] ? `<span class="cat-state cat-${esc(r.state)}">${STATE[r.state]}</span>` : ""}
      <div class="muted">Asked ${r.asked}× on ${r.days} day${r.days === 1 ? "" : "s"}${r.failed ? ` · failed ${r.failed}` : ""}${r.empty ? ` · empty ${r.empty}` : ""}
        · ${r.items} titles · ${r.secs} s on average, slowest ${r.slowest} s</div>
      ${r.error && r.state === "failing" ? `<div class="muted">${esc(r.error)}</div>` : ""}</div>`;
    const bad = d.rows.filter((r) => r.state !== "ok"), fine = d.rows.filter((r) => r.state === "ok");
    box.innerHTML = `<div class="panel">${!d.rows.length ? '<p class="muted small">No addon rows asked in the last 7 days.</p>'
      : `${bad.length ? bad.map(row).join("") : '<p class="muted small">Every row answered, quickly and with titles.</p>'}
        ${fine.length ? `<details class="cat-fine"><summary class="small">${fine.length} row${fine.length === 1 ? "" : "s"} fine</summary>${fine.map(row).join("")}</details>` : ""}`}</div>`;
  }

  // AIOStreams' releases since our forks' (server/aioreleases.py; the owner's a2 and a9, 2026-12-12: no automatic merges,
  // a weekly list of what changed): each one's new, fixed and breaking, security fixes marked; nothing is taken by itself
  function aioReleases(box, d) {
    if (!box?.isConnected) return;
    const day = (t) => new Date(t * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
    const WHAT = { "new look": "the new look", cut: "Encore streams (the cut)" };
    const KIND = { features: "New", fixes: "Fix", breaking: "Breaking", security: "Security" };
    const bases = d.bases.map((b) => `${esc(WHAT[b.what] || b.what)} on <b>${esc(b.tag)}</b>`).join(" · ");
    const rel = (r) => `<div class="aio-rel small" data-aio-tag="${esc(r.tag)}"><b>${esc(r.tag)}</b> <span class="muted">${esc(day(r.at))}</span>
      ${r.security ? '<span class="cat-state cat-failing">Security</span>' : ""}${r.breaking ? '<span class="cat-state cat-empty">Breaking</span>' : ""}
      <div class="muted">${[r.features && `${r.features} new`, r.fixes && `${r.fixes} fix${r.fixes === 1 ? "" : "es"}`, r.breaking && `${r.breaking} breaking`].filter(Boolean).join(" · ") || "No notes"}
        · newer than ${r.past.map((w) => esc(WHAT[w] || w)).join(" and ")}</div>
      ${r.lines.length ? `<ul class="aio-lines">${r.lines.map((l) => `<li><span class="muted">${KIND[l.kind] || ""}</span> ${esc(l.text)}</li>`).join("")}</ul>` : ""}</div>`;
    box.innerHTML = `<div class="panel"><p class="small">${bases || "Our forks' starting releases aren't known here."}</p>
      ${!d.on ? '<p class="muted small">Not read on this server (AIOSTREAMS_RELEASES_URL is empty).</p>'
        : !d.checked ? '<p class="muted small">Not read yet: it reads them within a minute of starting, then every 12 hours.</p>'
        : d.releases.length ? d.releases.map(rel).join("") + (d.more ? `<p class="muted small">And ${d.more} older.</p>` : "")
        : `<p class="muted small">Nothing newer: ${esc(d.latest || "their newest")} is their newest.</p>`}
      <p class="muted small">${d.checked ? `Read ${esc(new Date(d.checked * 1000).toLocaleString())}` : ""}${d.error ? ` · ${esc(d.error)}` : ""}</p></div>`;
  }

  // Zilean, yours beside the public one (server/zilean.py; the owner's i3, 2026-12-15): each search's counts, and whether
  // yours has caught up (their s1: AIOStreams switches to it then)
  function zileanPanel(box, d) {
    if (!box?.isConnected) return;
    const n = (x) => x == null ? "–" : String(x);
    const row = (r) => `<tr data-zl="${esc(r.q)}"><td>${esc(r.q)}</td><td><b>${n(r.ours)}</b>${r.ours_error ? ` <span class="muted small" title="${esc(r.ours_error)}">failed</span>` : ""}</td>
      <td>${n(r.public)}${r.public_error ? ` <span class="muted small" title="${esc(r.public_error)}">failed</span>` : ""}</td>
      <td>${r.ours != null && r.public != null ? (r.ours >= r.public ? "✓" : `${r.public - r.ours} fewer`) : ""}</td></tr>`;
    box.innerHTML = `<div class="panel">${!d.on ? '<p class="muted small">Not set up: add your Zilean\'s address on Profiles &amp; server → Server settings → Zilean.</p>'
      : !d.checked ? `<p class="muted small">${d.busy ? "Asking both now…" : "Not asked yet: it asks within a few minutes of starting, then every 6 hours (or Check now)."}</p>`
      : `<p class="small zl-verdict">${d.ready ? `<b>Yours answers as the public one</b>: ready for your AIOStreams to use it.`
          : `Yours matches the public one on <b>${d.matched} of ${d.of}</b> searches: not yet.`}</p>
        <table class="zl-table small"><thead><tr><th>Search</th><th>Yours (${esc(d.ours)})</th><th>Public (${esc(d.public || "none")})</th><th></th></tr></thead>
        <tbody>${d.searches.map(row).join("")}</tbody></table>
        <p class="muted small">Asked ${esc(new Date(d.checked * 1000).toLocaleString())}${d.busy ? " · asking again now…" : ""}</p>`}</div>`;
  }

  // Put right by itself (server/epshift.py; the owner's pick, 2026-12-11: "You can see and undo what it changed"): the
  // releases numbered another way than a show's list that Encore plays each episode's right file of, why, and Undo
  function fixes(box, d) {
    if (!box?.isConnected) return;
    const words = ["", "one", "two", "three"];
    const how = (f) => {
      const n = Math.abs(f.shift), by = `${words[n] || n} ${f.shift < 0 ? "lower" : "higher"}`;
      const ex = Math.max(f.start, 1 - f.shift);   // (the first episode it has a file for)
      return `Numbered ${by} ${f.start > 1 ? `from E${f.start}` : "all season"}: its file E${ex + f.shift} plays for E${ex}`;
    };
    const when = (t) => new Date(t * 1000).toLocaleDateString([], { month: "short", day: "numeric" });
    const list = d.fixes || [];
    box.innerHTML = `<div class="panel">${list.length ? list.map((f, i) => `<div class="problem fix-row" data-fix="${i}">
        <div class="fix-text"><div><b>${esc(f.name)}</b> · Season ${f.season} <span class="muted small">${esc(when(f.at))}</span></div>
        <div class="small">${esc(how(f))}</div>
        <div class="muted small">${esc(f.release)} · ${esc(f.why)}${f.who ? ` (${esc(f.who)})` : ""}</div></div>
        <button class="btn small" data-undo="${i}">Undo</button></div>`).join("")
      : '<p class="muted small">Nothing yet. When a release numbers a season another way than the show\'s list, it shows here.</p>'}</div>`;
    box.querySelectorAll("[data-undo]").forEach((b) => {
      b.onclick = async () => {
        const f = list[+b.dataset.undo];
        try {
          await api("/api/admin/tv/autofixes/undo", { method: "POST", body: { show: f.show, season: f.season, rkey: f.rkey } });
          toast(`Undone: ${f.name} season ${f.season} plays that release as numbered`);
          fixes(box, { fixes: list.filter((x) => x !== f) });
        } catch (er) { toast(er.message); }
      };
    });
  }

  async function serverStats(el) {
    if (!el) return;
    el.innerHTML = `<h2>Health</h2><div id="ss-health"><p class="muted small">Loading…</p></div>
      <h2>What went wrong</h2>
      <p class="muted small">Counted each day and kept 60 days: the server's errors, the pages', other services that failed, playback that didn't start or stopped,
        Live TV lists and guides not read, and recordings that failed. From Sunday to Tuesday, admins get "What went wrong last week" in Alerts when anything did.</p>
      <div id="ss-wrong"><p class="muted small">Loading…</p></div>
      <h2>Addon rows</h2>
      <p class="muted small">Each addon row Home and Discover asked for in the last 7 days: the ones that failed, came back empty or were slow first.
        A row that's often empty is usually a list the addon can't fill (a service you don't have, a key it lacks).</p>
      <div id="ss-cats"><p class="muted small">Loading…</p></div>
      <div class="shelf-head"><h2>AIOStreams</h2><button class="btn small" id="aio-check">Check now</button></div>
      <p class="muted small">Their releases since the ones Encore's new look and Encore streams start from. Nothing is taken by itself: say which to take.
        From Sunday to Tuesday, admins get "AIOStreams: new releases last week" in Alerts when they put any out.</p>
      <div id="ss-aio"><p class="muted small">Loading…</p></div>
      <div class="shelf-head"><h2>Zilean</h2><button class="btn small" id="zl-check">Check now</button></div>
      <p class="muted small">Your own Zilean beside the public one: the same searches, how many each finds (every 6 hours). When yours finds as many for each,
        it's ready to be the one your AIOStreams asks.</p>
      <div id="ss-zilean"><p class="muted small">Loading…</p></div>
      <h2>Put right by itself</h2>
      <p class="muted small">Releases that number a season another way than the show's list (most often a two-part episode in one file, so every file after it is one lower).
        Encore plays each episode's right file from them, for everyone. Undo plays a release as it's numbered again, and Encore won't work that one out again.</p>
      <div id="ss-fixes"><p class="muted small">Loading…</p></div>
      <h2>Bandwidth</h2>
      <div id="bw-panel"><p class="muted small">Loading…</p></div>
      <div class="shelf-head"><h2>Speed</h2><span><button class="btn small" id="sp-refresh">Refresh</button> <button class="btn small" id="sp-clear">Start again</button>
        <a class="btn small" id="sp-export" href="/api/admin/diagnostics?download=1" download>Export</a></span></div>
      <p class="muted small">How long things take, since the server started: this server, what it waits on, and what each device saw.
        Export saves Speed, Bandwidth, the problems, Server stats and the server's last log lines as one file (no keys, tokens or addon links), to look at or send.</p>
      <div id="speed-panel"><p class="muted small">Loading…</p></div>
      <div class="shelf-head"><h2>Server errors</h2><button class="btn small" id="clear-problems" hidden>Clear</button></div>
      <div id="ss-errors"><p class="muted small">Loading…</p></div>`;
    const problem = (p) => `<div class="problem"><div><b>${esc(p.where)}</b> <span class="muted small">${new Date(p.at * 1000).toLocaleString()}</span></div>
      <div class="small">${esc(p.error)}</div>${p.trace?.length ? `<div class="muted small mono">${p.trace.map(esc).join("<br>")}</div>` : ""}</div>`;
    const tick = async () => {
      if (!el.isConnected) return;
      try {
        const [st, probs] = await Promise.all([api("/api/admin/status"), api("/api/admin/errors").catch(() => null)]);
        if (!el.isConnected) return;
        const h = st.health || {};
        $("#ss-health").innerHTML = `<div class="stat-row">
          <div class="stat"><span class="muted small">Up for</span><b>${esc(fmtUptime(h.uptime))}</b></div>
          <div class="stat"><span class="muted small">Connections</span><b>${Object.values(h.connections || {}).reduce((a, b) => a + b, 0)} / ${h.max_connections}</b></div>
          <div class="stat"><span class="muted small">Streams relayed</span><b>${h.relays} / ${h.max_relays}</b></div>
          <div class="stat"><span class="muted small">Threads</span><b>${h.threads}</b></div>
          <div class="stat"><span class="muted small">Cache hits</span><b>${h.cache_hit_rate == null ? "–" : Math.round(h.cache_hit_rate * 100) + "%"}</b></div></div>`;
        const problems = probs ? [...probs.errors, ...probs.page_errors].sort((a, b) => b.at - a.at) : [];
        $("#ss-errors").innerHTML = `<div class="panel">${problems.length ? problems.slice(0, 30).map(problem).join("") : '<p class="muted small">Nothing went wrong lately.</p>'}</div>`;
        $("#clear-problems").hidden = !problems.length;
      } catch (e) { $("#ss-health").innerHTML = `<p class="muted small">${esc(e.message)}</p>`; }
      setTimeout(tick, 10000);
    };
    tick();
    api("/api/admin/problems").then((d) => wrong($("#ss-wrong"), d)).catch((e) => { $("#ss-wrong").innerHTML = `<p class="muted small">${esc(e.message)}</p>`; });
    api("/api/admin/catalog-health").then((d) => catHealth($("#ss-cats"), d)).catch((e) => { $("#ss-cats").innerHTML = `<p class="muted small">${esc(e.message)}</p>`; });
    const aio = () => api("/api/admin/upstream").then((d) => aioReleases($("#ss-aio"), d)).catch((e) => { $("#ss-aio").innerHTML = `<p class="muted small">${esc(e.message)}</p>`; });
    aio();
    // Check now: reads them in the background; looks every 2 s, up to 20 s, until the read is done (GitHub can be slow)
    $("#aio-check").onclick = async () => {
      try {
        const mark = (d) => `${d.checked}|${d.error}`, was = mark(await api("/api/admin/upstream"));
        await api("/api/admin/upstream/check", { method: "POST", body: {} });
        toast("Reading AIOStreams' releases…");
        for (let i = 0; i < 10; i++) {
          await new Promise((r) => setTimeout(r, 2000));
          const d = await api("/api/admin/upstream");
          if (mark(d) !== was || i === 9) { aioReleases($("#ss-aio"), d); break; }
        }
      } catch (er) { toast(er.message); }
    };
    const zl = () => api("/api/admin/zilean").then((d) => { zileanPanel($("#ss-zilean"), d); return d; }).catch((e) => { $("#ss-zilean").innerHTML = `<p class="muted small">${esc(e.message)}</p>`; });
    zl();
    // Check now: asks both in the background (up to a few minutes when one is slow); looks every 3 s until it's done
    $("#zl-check").onclick = async () => {
      try {
        const was = (await api("/api/admin/zilean")).checked;
        await api("/api/admin/zilean/check", { method: "POST", body: {} });
        toast("Asking both Zileans…");
        for (let i = 0; i < 100; i++) {
          await new Promise((r) => setTimeout(r, 3000));
          if (!$("#ss-zilean")?.isConnected) break;
          const d = await zl();
          if (d && d.checked !== was && !d.busy) break;
        }
      } catch (er) { toast(er.message); }
    };
    api("/api/admin/tv/autofixes").then((d) => fixes($("#ss-fixes"), d)).catch((e) => { $("#ss-fixes").innerHTML = `<p class="muted small">${esc(e.message)}</p>`; });
    bandwidth($("#bw-panel"));
    speed($("#speed-panel"));
    $("#sp-refresh").onclick = () => speed($("#speed-panel"));
    $("#sp-clear").onclick = async () => { try { await api("/api/admin/speed/clear", { method: "POST" }); speed($("#speed-panel")); } catch (er) { toast(er.message); } };
    $("#clear-problems").onclick = async () => {
      try { await api("/api/admin/errors", { method: "DELETE" }); $("#ss-errors").innerHTML = '<div class="panel"><p class="muted small">Nothing went wrong lately.</p></div>'; $("#clear-problems").hidden = true; }
      catch (er) { toast(er.message); }
    };
  }

  async function renderAdmin(tok) {
    if (!state.me.is_admin) { view.innerHTML = '<div class="empty">Admins only.</div>'; return; }
    // after a change here, the page stays as it is (and where you'd scrolled to) until it's redrawn
    const again = !!view.querySelector("#admin-page");
    if (!again) view.innerHTML = loading();
    const y = again ? (view.scrollTop || window.scrollY) : 0;
    try {
      const [{ users, tv_features: tvf = [] }, st, used, conf, ad] = await Promise.all([api("/api/admin/users"), api("/api/admin/status"),
        Features.has("admin_storage") ? api("/api/admin/storage").catch(() => null) : null, api("/api/admin/settings").catch(() => null),
        api("/api/admin/tv/addons").catch(() => null)]);
      const usage = (id) => {   // flag admin_storage: what this profile downloaded to the server
        const u = used?.profiles?.[id]; if (!used) return "";
        const parts = u ? [u.songs && `${u.songs} song${u.songs === 1 ? "" : "s"}, ${fmtBytes(u.songs_bytes)}`, u.videos && `${u.videos} video${u.videos === 1 ? "" : "s"}, ${fmtBytes(u.videos_bytes)}`].filter(Boolean) : [];
        return `<div class="muted small">Downloaded to the server: ${parts.length ? esc(parts.join(" · ")) : "nothing"}</div>`;
      };
      if (stale(tok)) return;
      view.innerHTML = `
        <h1 id="admin-page">Profiles & server</h1>
        <h2>Profiles</h2>
        <div class="panel">${users.map((u) => `<div class="user-row" data-uid="${u.id}">
            <div><b>${esc(u.username)}</b>${u.is_admin ? '<span class="pill">admin</span>' : ""}${u.id === state.me.id ? ' <span class="muted small">(you)</span>' : ""}
              <div class="muted small">${u.youtube ? "YouTube: " + esc(u.youtube.name || "signed in") : "Not signed in to YouTube"}</div>${usage(u.id)}</div>
            <div class="actions" style="margin:0">
              <button class="btn small" data-act="pw">Reset password</button>
              <button class="btn small" data-act="rename">Rename</button>
              ${u.id === state.me.id ? "" : `<button class="btn small" data-act="admin">${u.is_admin ? "Remove admin" : "Make admin"}</button>
                <button class="btn small danger" data-act="del">Delete</button>`}
            </div>${tvf.length && u.tv ? tvAccess(u, tvf, ad?.addons) : ""}</div>`).join("")}</div>
        ${tvf.includes("tv_addons") ? severalAddon(users) : ""}
        <h2>Add a profile</h2>
        <form class="panel row-form" id="new-user" autocomplete="off">
          <input class="field" name="username" placeholder="Profile name" required maxlength="32" autocapitalize="none">
          <input class="field" name="password" type="password" placeholder="Password (8+ characters)" required minlength="8" autocomplete="new-password">
          <label class="toggle"><input type="checkbox" name="is_admin"> Admin</label>
          <button class="btn accent">Add profile</button>
        </form>
        <p class="muted small">There's no sign-up page: only admins can add profiles. Tell the person their profile name and password.</p>
        ${ad && tvf.includes("tv_addons") ? addonsSection(ad) : ""}
        ${conf ? serverSettings(conf) : ""}
        <h2>Server</h2>
        <div class="stat-row">
          <div class="stat"><span class="muted small">Encore</span><b>${esc(st.version)}</b></div>
          <div class="stat"><span class="muted small">yt-dlp</span><b>${esc(st.ytdlp || "?")}</b></div>
          <div class="stat"><span class="muted small">ytmusicapi</span><b>${esc(st.ytmusicapi || "?")}</b></div>
          <div class="stat"><span class="muted small">Downloads</span><b>${fmtBytes(st.library_size)}</b></div>
          <div class="stat"><span class="muted small">Free disk</span><b>${fmtBytes(st.disk.free)}</b><div class="meter"><i style="width:${(100 * (st.disk.total - st.disk.free) / st.disk.total).toFixed(1)}%"></i></div></div>
        </div>
        <div class="setting"><span>Update yt-dlp and ytmusicapi<br><span class="muted small">YouTube changes often; these two keep up (playback and pages). ${st.auto_update ? "Checked automatically every day." : "Automatic updates are off."}
          ${st.update.running ? " Updating now…" : st.update.restart_pending ? ` Version ${esc(st.update.version)} installed; ${st.restart_on_update ? "the server restarts by itself when nothing is playing." : "restart the server to use it."}` : st.update.error ? " Last try failed: " + esc(st.update.error) : st.update.last ? " Last checked " + new Date(st.update.last * 1000).toLocaleString() + "." : ""}</span></span>
          <button class="btn" id="upd" ${st.update.running ? "disabled" : ""}>Check now</button></div>
        <div class="setting"><span>Update Encore<br><span class="muted small" id="enc-upd-status">${encoreUpdateText(st.encore_update)}</span></span>
          <button class="btn" id="enc-upd" ${st.encore_update.requested || st.encore_update.status?.state === "updating" ? "disabled" : ""}>Update now</button></div>
        <h2>Server stats</h2>
        <p class="muted small">Health, Bandwidth, Speed (with Export) and the server's errors are on Server stats${cfg.statsUrl?.() ? "" : " (Encore TV: Account → Server stats)"}.</p>
        ${cfg.statsUrl?.() ? `<div class="actions"><a class="btn" id="to-stats" href="${esc(cfg.statsUrl())}"${cfg.statsUrl().startsWith("#") ? "" : ' target="_blank" rel="noopener"'}>Server stats</a></div>` : ""}`;
      if (again) { if (view.scrollHeight > view.clientHeight) view.scrollTop = y; else window.scrollTo(0, y); }
      $("#new-user").onsubmit = async (e) => {
        e.preventDefault();
        const d = Object.fromEntries(new FormData(e.target));
        try { await api("/api/admin/users", { method: "POST", body: { ...d, is_admin: !!d.is_admin } }); toast(`Profile "${d.username}" added`); cfg.route(); } catch (er) { toast(er.message); }
      };
      if (conf) wireServerSettings();
      if (ad && tvf.includes("tv_addons")) wireAddons(ad);
      // Encore TV's movies and shows / Anime, per profile: who may use them, the lock, and the profile's addon
      view.querySelector(".panel").onchange = async (e) => {
        const x = e.target.closest("[data-extra]");
        if (x) {   // an added addon, on or off for this profile
          try { await api(`/api/admin/users/${+x.closest("[data-uid]").dataset.uid}/addons/${x.dataset.extra}`, { method: "POST", body: { on: x.checked } }); toast("Saved"); }
          catch (er) { toast(er.message); x.checked = !x.checked; }
          return;
        }
        const c = e.target.closest("[data-access]"); if (!c) return;
        const uid = +c.closest("[data-uid]").dataset.uid;
        try { await api(`/api/admin/users/${uid}`, { method: "POST", body: { [c.dataset.access]: c.checked } }); toast("Saved"); }
        catch (er) { toast(er.message); c.checked = !c.checked; }
      };
      wireSeveral();
      view.querySelector(".panel").onsubmit = async (e) => {
        const f = e.target.closest(".tv-addon-form"); if (!f) return;
        e.preventDefault();
        const uid = +f.closest("[data-uid]").dataset.uid, d = Object.fromEntries(new FormData(f));
        if (!d.url.trim()) { f.querySelector(".err").textContent = "Paste the addon's install link"; return; }
        const body = { url: d.url.trim(), add: d.how === "add" };   // (versions always play through this server: no choice to send)
        f.querySelector(".err").textContent = "";
        f.querySelector("button.accent").disabled = true;
        try { await api(`/api/admin/users/${uid}/addon`, { method: "POST", body, timeout: 45000 }); toast("Addon saved"); cfg.route(); }
        catch (er) { f.querySelector(".err").textContent = er.message; f.querySelector("button.accent").disabled = false; }
      };
      view.querySelector(".panel").onclick = async (e) => {
        const b = e.target.closest("[data-act]"); if (!b) return;
        const uid = +b.closest("[data-uid]").dataset.uid, u = users.find((x) => x.id === uid);
        try {
          if (b.dataset.act === "pw") {
            const p = await askPassword({ title: `New password for ${u.username}` }); if (!p) return;
            await api(`/api/admin/users/${uid}`, { method: "POST", body: { password: p.next } }); toast("Password reset. They've been signed out everywhere.");
          } else if (b.dataset.act === "rename") {
            const name = prompt("New profile name", u.username); if (!name?.trim()) return;
            await api(`/api/admin/users/${uid}`, { method: "POST", body: { username: name.trim() } });
          } else if (b.dataset.act === "admin") {
            await api(`/api/admin/users/${uid}`, { method: "POST", body: { is_admin: !u.is_admin } });
          } else if (b.dataset.act === "tv-addon") {
            const f = b.closest("[data-uid]").querySelector(".tv-addon-form"); f.hidden = !f.hidden; if (!f.hidden) f.querySelector("input").focus(); return;
          } else if (b.dataset.act === "tv-link-remove") {
            const x = (u.tv.addon?.links || []).find((l) => String(l.id) === b.dataset.lid);
            if (!confirm(`Remove ${x?.name || "this addon"} from ${u.username}'s addons? Where they stopped in its movies and shows is kept.`)) return;
            await api(`/api/admin/users/${uid}/addon/links/${b.dataset.lid}`, { method: "DELETE" });
          } else if (b.dataset.act === "tv-addon-remove") {
            if (!confirm(`Remove ${(u.tv.addon?.links || []).length > 1 ? "all of " + u.username + "'s addons" : u.username + "'s addon"}? Where they stopped in its movies and shows is kept.`)) return;
            await api(`/api/admin/users/${uid}/addon`, { method: "DELETE" });
          } else if (b.dataset.act === "del") {
            if (!confirm(`Delete ${u.username}? Their likes, playlists and history go too. Songs they downloaded stay on the server.`)) return;
            await api(`/api/admin/users/${uid}`, { method: "DELETE" });
          }
          cfg.route();
        } catch (er) { toast(er.message); }
      };
      $("#enc-upd").onclick = async (e) => {
        e.target.disabled = true;
        try {
          const u = await api("/api/admin/update-encore", { method: "POST" });
          $("#enc-upd-status").textContent = encoreUpdateText(u);
          toast(u.status ? "Asked the server to update. Encore restarts if there's something new." : "Saved the request, but the server's update service isn't set up yet (see the note next to the button).", 6000);
          // follow along; the page reloads by itself if a new version comes up
          let n = 0;
          const poll = async () => {
            if (location.hash !== "#/admin" || ++n > 60) return;
            try { const s = await api("/api/admin/status"); $("#enc-upd-status").textContent = encoreUpdateText(s.encore_update); if (s.version !== cfg.version) cfg.newVersion?.(); } catch { /* restarting */ }
            setTimeout(poll, 5000);
          };
          setTimeout(poll, 3000);
        } catch (er) { toast(er.message); e.target.disabled = false; }
      };
      $("#upd").onclick = async (e) => {
        const b = e.currentTarget;
        b.disabled = true;
        try { await api("/api/admin/update-ytdlp", { method: "POST" }); toast("Checking for a new yt-dlp…"); setTimeout(cfg.route, 4000); }
        catch (er) { toast(`Couldn't check for a new yt-dlp: ${er.message}`); b.disabled = false; }
      };
    } catch (e) { if (!stale(tok)) view.innerHTML = failed(e); }
  }

  const fmtUptime = (s) => (s >= 86400 ? `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h` : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min` : `${Math.floor((s || 0) / 60)} min`);

  // What the server's update service (tools/auto-update.sh) last said, for the admin page.
  function encoreUpdateText(u) {
    const s = u?.status;
    if (!s) return `Checks for updates every hour once it's set up. Run this once on the server: sudo sh tools/install-auto-update.sh${u?.requested ? " (your request will run then)" : ""}`;
    const when = s.at ? new Date(s.at * 1000).toLocaleString() : "";
    if (u.requested) return "Update requested; starting in a few seconds…";
    return `${s.message || s.state} (${when}). Checked every hour.`;
  }
  return { renderAdmin, askPassword, serverStats };
};
