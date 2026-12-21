# The switch to the new look: what's left, and a date (the owner's i2, 2026-12-18)

The owner's i2 on the stretch-7 page: "plan the switch: a list of what's left and a date". And in chat the same day:
"When we have parity between today's pages and the new look, release as 0.3.00" (written 0.3.0 in the version
files). Two milestones, then:

1. **0.3.0, parity:** the release that closes the last gap below. The new look does everything today's page does
   (except what the owner said no to), but `/` is still today's page.
2. **The switch:** `/` becomes the new look, today's page moves to `/classic/` for a while, then goes. The owner's
   w5 (2026-12-18): the switch is its own release after 0.3.0, so a problem in one is easy to tell from the other;
   and in the solo-9 briefing, the switch at the end of December.

## Where it stands (2026-12-18)

Every item of the audit (the 2026-12-17 page, ~90 gaps) is built, except DeArrow (not wanted). The stretch-7 page's
answers went out in 0.2.448 (w2, k2, t2, t3, p2, p4, i1) and 0.2.450 (n1: the TV app's channel keys, Record, the
phone's volume keys and mic, chapter sleep; n3: light themes, a TV's settings as cards, the Compact list, More on a
title's page, the passkey site lock). The TV app's next build carries n1's app half.

## A. Gaps still open before 0.3.0

Built in 0.2.451: Encore's own sign-in when signed out (a TV's code first, name and password, a passkey, first
setup with the setup code), the first start (`/api/tv/profiles/start`, a locked TV back into its kid, Who's watching?
on a TV with two profiles), a film's sound alone while a phone's screen is off, the Encore TV app to download in a
browser (Settings → About), and an admin's sign-in in the app telling the server its certificate for passkeys.
`tests/newlook_parity.json` no longer marks any of today's server calls as left out for sign-in or the app.

The last three were the owner's to answer; all answered on the stretch-8 page (2026-12-18), none needs building:

| What | The owner's answer |
|---|---|
| Plays in today's player when the app's "Play in the app's player" is off | w3: the app's own player for everyone, no switch: nothing to build |
| Settings → Your other settings (today's Account) | w4: stays until the switch, goes with today's page |
| p4: Text only's 480p cap in the TV app's own player | p1: browsers only |

**0.3.0** (built in solo 9, 2026-12-18) holds, besides those answers, the stretch-8 page's t1 and d1:
- t1: a kids profile doesn't see "Watch on other services" (`/api/tv/addon/where` answers nothing for a kid, in both
  looks, and the new look's `WhereElse` hides itself).
- d1, all five design changes: a computer's title page shows Your list, Follow and Remind me as their own buttons
  (a TV keeps one More); the Compact list shows Home's rows as lists (picture beside the title); the player follows
  a light theme (light bars, dark buttons, the page's colour around the picture); a TV's settings open their choices
  full screen; the site lock is kept apart for each look (`encore.next.siteLock`, carried over once from today's).

## B. The switch itself (its own release, after 0.3.0)

1. **Server** (`serve_tv_static` in `server/tv.py`): `/` serves `next/index.html`, `/classic/` today's
   `index.html`, `/next/` stays as another name for `/` (shared links use `/next/#…`). The new look's files already
   have `/next/static/…` addresses: no rebuild for that. (S)
2. **Today's links:** the app's notifications (`#/alerts`, `#/play/…`), the Play Next row, `#/open?u=`,
   `#/pair/<code>` and the manifest's shortcuts use today's hash routes: translate them as the page starts (the new
   look's `todaysLinkPath`, `alertHref`), anything unknown to `/classic/#…`. (M)
3. **The service worker** (`web-tv/sw.js`) answers every page load with its cached `/`: browsers would keep showing
   today's page, and `/classic/` too. The switch release ships a worker that no longer answers page loads (or takes
   itself away). The one step that must not be missed. (S)
4. **The apps:** no app build. The TV app opens `$server/`. "Play in the app's player" on by default; today's Try it,
   Turn off, "Open it first here" and the `encore.newLook` keys go. (S)
5. **Ways back:** the new look's "Today's page" (menu, `leaveNewLook`, the PIN lock's) go to `/classic/`. (S)
6. **Today's page under `/classic/`:** its files stay where they are (`/app.js`, `/shared/*`, `/vendor/*`; the new
   look uses some of them too); its own jumps to `/next/` go. (S)
7. **Checks:** `tests/tv_web_test.mjs` drives today's page at `/` in many blocks: point them at `/classic/` (they go
   when it does), rewrite the Try it blocks; `tv_smoke_test.py`'s `/next/` and worker checks. (M)
8. **On the onn box first:** one full pass as the test profile with the new look at `/`, before the release.
9. Unaffected: the Roku (it polls the screens API) and the music app (its own site).

**Prepared (solo 9, 2026-12-19, branch `roadie/switch`, fork branch `encore-switch`; not released):** B1 (the server:
`/`, `/index.html` and an address with no file serve the new look; `/classic/` today's page), B2 (the new look's
`todaysLinkAtStart`: today's `#/account`, `#/watch/…`, `#/title/…`, today's `#/play/<key>` and `#/next/…` go on to its
own pages, as it starts and as a new hash while it's up), B3 (the worker leaves page loads alone), B4 (today's Account:
"Open it" in place of Try it / Turn off; the new look's Switch back gone, "Play in the app's player" on unless turned
off, kept as "0"), B5 (`toTodays`, Today's page, an alert it has no page for, the PIN lock's fallback: `/classic/`),
B6 (`NewLook.open` stays put at `/classic/`; Who's watching? starts the new look again at `/`, or at `/next/` when
opened there), B7 in part (tv_smoke_test's switch checks; tv_web_test's today's-page blocks at `/classic/`, the Try it
blocks rewritten, the TV's pairing QR opening the new look at `/`, the app starting at `/`). Rebased onto 0.3.4 (2026-12-21; the fork's `encore-switch` onto its `encore` with Discover, a225aec91). Then onto 0.3.9 (the same day: `roadie/switch-0309`, the fork's `encore-switch-0309` 311ef276c on its `encore` c513a7d33). Left:
GitHub's Checks green on it (runs so far fixed what they found: today's sign-in, a phone's Play in the app, the remote's
reach checks); B8 the box pass.

About one stretch. **The switch: Wednesday 30 December** (the owner: the end of December in the solo-9 briefing,
the day on the solo-9 page's s9a, 2026-12-19), its own release after 0.3.0 (w5). A candidate may be prepared before then, but it isn't released until that date.

## C. Then

- Today's page stays at `/classic/` until **the end of January 2027** (the owner's w1, 2026-12-18; the yearly recap
  runs to 31 January in both looks too), with "Today's page" in the new look's menu. Then it goes: `web-tv/app.js` and the parts of
  `web-shared/` only it uses, its checks, `test_newlook_parity.py`.
- `docs/encore-tv.md`'s "The new look" section is out of date (it still says many things "stay on today's page"):
  rewrite it at the switch.

## D. Not carried over (the owner's answers)

DeArrow; live chat in the TV's panel (n2, not now); the Roku (shelved); Live TV's Pick its guide… (gaps page d4);
a frame-rate setting and a lighter copy (a8); Home's Spotlight (the new look's own hero); the phone's cast queue
into the profile's queue (q1, leave); sound and caption looks kept per look (s5: after the switch only the new
look's count).

## E. Not sure yet (or settled since)

- The plan's §8 said the app's native controls (`ControlsStyle.kt`) retire; the owner's w6: keep them as a setting.
- The passkey for the app (`/api/passkey/app-cert`): the new look sends it since 0.2.451 (`registerAppCert`).
- No full pass of the new look on the onn box yet (step B8).
