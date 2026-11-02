"use strict";
// Text boxes on a TV remote (Encore TV's SpatialNav and Encore's TvBox): moving onto one doesn't bring up the keyboard
// (it would cover the page and take the arrows); OK (or a tap) on it does. Every text box is read-only until then
// (pages draw new ones all the time: a watcher keeps up), and goes back to read-only once you move off it.
//   TextLock.start(bridge)   in remote mode only; bridge: the app's (showKeyboard), or none in a browser
//   TextLock.locked(el)      the arrows treat a locked box like a button (left/right move on, not along its text)
//   TextLock.open(el)        a box opened on purpose (a search box that appears after OK on a button): focus it,
//                            ready to type, with the keyboard
window.TextLock = (() => {
  const TEXT = "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=color]):not([type=button]):not([type=submit]):not([type=reset]):not([type=hidden]):not([type=file]), textarea";
  let bridge = null, unlocking = false, on = false;
  function lock(el) {
    if (el.matches?.(TEXT) && !el.readOnly && !el.dataset.typing) { el.readOnly = true; el.dataset.tvlock = "1"; }
  }
  const locked = (el) => el?.dataset?.tvlock === "1" && el.readOnly === true;
  function unlock(el) {
    el.readOnly = false;
    delete el.dataset.tvlock;
    el.dataset.typing = "1";
    try { const n = el.value.length; el.setSelectionRange(n, n); } catch { /* (some types have no caret) */ }
    if (bridge?.showKeyboard) { try { bridge.showKeyboard(); return; } catch { /* an older app */ } }
    unlocking = true;   // (a browser: focusing it again, now writable, brings up the keyboard)
    try { el.blur(); el.focus({ preventScroll: true }); } finally { unlocking = false; }
  }
  const lockAll = (root) => { if (root.nodeType !== 1) return; lock(root); root.querySelectorAll?.(TEXT).forEach(lock); };
  function start(b) {
    if (on) return;
    on = true;
    bridge = b || null;
    lockAll(document.body);
    new MutationObserver((ms) => { for (const m of ms) m.addedNodes.forEach(lockAll); }).observe(document.body, { childList: true, subtree: true });
    // OK on a locked box: now type (before the page's own keys see it: it isn't a submit)
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.altKey || e.ctrlKey || e.metaKey || !locked(e.target)) return;
      e.preventDefault();
      e.stopPropagation();
      unlock(e.target);
    }, true);
    document.addEventListener("click", (e) => { if (locked(e.target)) unlock(e.target); });   // (a tap, or a mouse)
    // moved off the box: read-only again. Not when the window itself lost focus (the TV's keyboard opening over the
    // app does that, and the box blurs too): the box is still the page's focus then, and is kept as it is
    document.addEventListener("focusout", (e) => {
      const el = e.target;
      if (unlocking || !el.dataset?.typing) return;
      setTimeout(() => {
        if (document.activeElement === el || !el.dataset.typing) return;
        delete el.dataset.typing;
        lock(el);
      }, 0);
    });
  }
  function open(el) {
    el.focus({ preventScroll: true });
    if (on && !el.dataset.typing && (locked(el) || (el.matches?.(TEXT) && !el.readOnly))) unlock(el);   // (not a box that's read-only by design)
  }
  return { start, locked, open };
})();
