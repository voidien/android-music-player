// What a YouTube link points at (the apps are handed links by other apps: a browser, Discord, YouTube's Share menu).
// Pure: no page needed. Both pages use it (/shared/links.js), each makes its own route from the answer.
//
//   YtLink.parse("https://youtu.be/dQw4w9WgXcQ?t=1m30s")  ->  { kind: "video", id: "dQw4w9WgXcQ", t: 90 }
//   kinds: video (id, t, list), playlist (id), channel (id: "UC…" or "@handle"), search (q), album (id), artist (id)
//   YtLink.find("look at this https://youtu.be/… cool")   ->  the first http(s) link in some shared text, or ""
// Anything else (another site, a page that isn't one of these): null.
(function (root) {
  const HOST = /^(?:(?:www|m|music)\.)?(?:youtube\.com|youtube-nocookie\.com)$|^youtu\.be$/i;
  const VIDEO = /^[A-Za-z0-9_-]{11}$/, LIST = /^[A-Za-z0-9_-]{10,64}$/, CHANNEL = /^UC[A-Za-z0-9_-]{22}$/, ALBUM = /^MPRE[A-Za-z0-9_-]{4,40}$/;

  // 90, "90", "90s", "1m30s", "1h2m3s" -> seconds (0 when it isn't one)
  function seconds(s) {
    if (!s) return 0;
    if (/^\d+$/.test(s)) return Math.min(+s, 86400 * 2);
    const m = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/i.exec(s);
    return m && (m[1] || m[2] || m[3]) ? Math.min((+m[1] || 0) * 3600 + (+m[2] || 0) * 60 + (+m[3] || 0), 86400 * 2) : 0;
  }

  function parse(text) {
    let u;
    try { u = new URL(String(text || "").trim()); } catch { return null; }
    if (!/^https?:$/.test(u.protocol) || !HOST.test(u.hostname)) return null;
    const host = u.hostname.toLowerCase(), q = u.searchParams;
    let seg;
    try { seg = u.pathname.split("/").filter(Boolean).map(decodeURIComponent); } catch { return null; }
    const t = seconds(q.get("t") || q.get("start"));
    const list = LIST.test(q.get("list") || "") ? q.get("list") : "";
    const video = (id) => (VIDEO.test(id || "") ? { kind: "video", id, ...(t ? { t } : {}), ...(list ? { list } : {}) } : null);
    if (host === "youtu.be") return video(seg[0]);
    switch (seg[0]) {
      case "watch": return video(q.get("v")) || (list ? { kind: "playlist", id: list } : null);
      case "shorts": case "live": case "embed": case "v": return video(seg[1]);
      case "playlist": return list ? { kind: "playlist", id: list } : null;
      case "channel":
        if (CHANNEL.test(seg[1] || "")) return host === "music.youtube.com" ? { kind: "artist", id: seg[1] } : { kind: "channel", id: seg[1] };
        return null;
      case "browse":
        if (host === "music.youtube.com" && ALBUM.test(seg[1] || "")) return { kind: "album", id: seg[1] };
        if (host === "music.youtube.com" && CHANNEL.test(seg[1] || "")) return { kind: "artist", id: seg[1] };
        return null;
      case "results": case "search": return q.get("search_query") || q.get("q") ? { kind: "search", q: (q.get("search_query") || q.get("q")).slice(0, 200) } : null;
      case "c": case "user": return seg[1] ? { kind: "search", q: seg[1].slice(0, 100) } : null;   // old channel names: a search finds them
      default:
        if (/^@[^/\s]{1,60}$/.test(seg[0] || "")) return { kind: "channel", id: seg[0] };
        return null;
    }
  }

  // the first web link in some shared text ("Title https://youtu.be/…")
  function find(text) {
    const m = /https?:\/\/[^\s<>"']+/i.exec(String(text || ""));
    return m ? m[0].replace(/[).,;!?]+$/, "") : "";
  }

  const api = { parse, find, seconds };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.YtLink = api;
})(typeof window !== "undefined" ? window : globalThis);
