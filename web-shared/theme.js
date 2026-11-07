"use strict";
// Theme engine. Loaded in <head> so the saved theme applies before first paint.
// A theme is three colors (background, accent, secondary); everything else
// (cards, borders, text, contrast on buttons) is derived so any combo stays readable.
(function () {
  const PRESETS = [
    { id: "encore", name: "Encore", bg: "#0f0f10", accent: "#ff4d5a", accent2: "#5cb8ff" },
    { id: "midnight", name: "Midnight", bg: "#0d0d0f", accent: "#e6e6e6", accent2: "#8a8aff" },
    { id: "ember", name: "Ember", bg: "#14110f", accent: "#f2a541", accent2: "#7bc4a4" },
    { id: "swamp", name: "Acid Swamp", bg: "#0e1410", accent: "#b6e33a", accent2: "#c77dff" },
    { id: "violet", name: "Psych Violet", bg: "#130f1c", accent: "#ff6ec7", accent2: "#7cf2e8" },
    { id: "ocean", name: "Ocean", bg: "#0b1418", accent: "#4fc3f7", accent2: "#ffd166" },
    { id: "daylight", name: "Daylight", bg: "#f6f4f1", accent: "#d81b2c", accent2: "#0f6fb3" },
    { id: "paper", name: "Paper Mint", bg: "#eef4f0", accent: "#2f6f4f", accent2: "#b4537a" },
    // (the owner picked these three, 0.2.119)
    { id: "oled", name: "OLED Black", bg: "#000000", accent: "#f0f0f0", accent2: "#5cb8ff" },   // true black: an OLED's pixels (or a TV's backlight zones) off
    { id: "sakura", name: "Sakura Night", bg: "#16111f", accent: "#ff8fb8", accent2: "#b9a6ff" },   // cherry blossom on a night sky
    { id: "crt", name: "Retro CRT", bg: "#0a0f0a", accent: "#ffb000", accent2: "#33ff66" },   // phosphor amber and terminal green
  ];
  const KEY = "theme";

  const hex = (h) => {
    h = String(h || "").replace("#", "");
    if (h.length === 3) h = h.split("").map((c) => c + c).join("");
    const n = parseInt(h, 16);
    return /^[0-9a-f]{6}$/i.test(h) ? [(n >> 16) & 255, (n >> 8) & 255, n & 255] : null;
  };
  const toHex = (rgb) => "#" + rgb.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");
  const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);
  const lum = (rgb) => {
    const c = rgb.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const isLight = (bg) => contrast([0, 0, 0], bg) > contrast([255, 255, 255], bg);
  // (dir: the surface whose lightness says which way to go, the page's own colour: a card can be on the other side of grey)
  const readable = (c, bg, min, dir = bg) => {
    const target = isLight(dir) ? [0, 0, 0] : [255, 255, 255];
    for (let t = 0; t <= 1 && contrast(c, bg) < min; t += 0.05) c = mix(c, target, 0.05);
    return c;
  };

  function palette(t) {
    const bg = hex(t.bg) || hex("#0f0f10");
    const light = isLight(bg);
    const fg = light ? [24, 24, 27] : [241, 241, 243];
    // text, the accents and red are readable (4.5:1) on cards too, the surface furthest from the page's own colour (the
    // UI audit, 2026-11-06, the owner's yes: light themes' grey text was 4.1:1 there, and a custom colour could make
    // the red unreadable). The two accents are text in places (links, a picked chip), not only buttons
    const card = mix(bg, fg, 0.08);
    const accent = readable(readable(hex(t.accent) || hex("#ff4d5a"), bg, 3.2), card, 4.5, bg);
    const accent2 = readable(readable(hex(t.accent2) || hex("#5cb8ff"), bg, 3.2), card, 4.5, bg);
    const text = readable(mix(fg, accent, 0.02), bg, 7);
    const muted = readable(readable(mix(text, bg, light ? 0.4 : 0.38), bg, 4.5), card, 4.5, bg);
    const danger = readable(hex(light ? "#b42318" : "#e2675b"), card, 4.5, bg);
    // a toast's button (Undo, Watch now): the accent on the toast's own colour, the page's text (it was 2.88:1: the audit's
    // change 37; 4.6, as the rounding to a colour can take a little off)
    const toastAct = readable(accent, text, 4.6, text);
    return {
      "--bg": toHex(bg),
      "--bg2": toHex(mix(bg, fg, light ? 0.05 : 0.04)),
      "--card": toHex(card),
      "--line": toHex(mix(bg, fg, light ? 0.18 : 0.16)),
      "--text": toHex(text),
      "--muted": toHex(muted),
      "--accent": toHex(accent),
      "--accent2": toHex(accent2),
      "--on-accent": contrast([20, 16, 10], accent) >= contrast([255, 255, 255], accent) ? "#14100a" : "#ffffff",
      "--danger": toHex(danger),
      "--toast-act": toHex(toastAct),
      "--topbar-bg": `rgba(${bg.map(Math.round).join(",")}, .92)`,
      "--player-bg": `rgba(${mix(bg, fg, 0.05).map(Math.round).join(",")}, .97)`,
      "--shadow": light ? "rgba(0,0,0,.18)" : "rgba(0,0,0,.5)",
      "color-scheme": light ? "light" : "dark",
    };
  }

  function apply(t) {
    const p = palette(t), root = document.documentElement.style;
    for (const [k, v] of Object.entries(p)) root.setProperty(k, v);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = p["--bg"];
    return p;
  }

  function load() {
    try {
      const t = JSON.parse(localStorage.getItem(KEY) || "null");
      if (t && t.bg) return t;
    } catch { /* ignore */ }
    return { ...PRESETS[0] };
  }

  function save(t) {
    try { localStorage.setItem(KEY, JSON.stringify(t)); } catch { /* ignore */ }
    apply(t);
  }

  window.Theme = { PRESETS, apply, load, save, palette, contrast: (a, b) => contrast(hex(a), hex(b)) };
  apply(load());
})();
