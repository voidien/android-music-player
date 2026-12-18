# The switch to the new look: what's left, and a date (the owner's i2, 2026-12-18)

The owner's i2 on the stretch-7 page: "plan the switch: a list of what's left and a date". And in chat the same day:
"When we have parity between today's pages and the new look, release as 0.3.00" (written 0.3.0 in the version
files). Two milestones, then:

1. **0.3.0, parity:** the release that closes the last gap below. The new look does everything today's page does
   (except what the owner said no to), but `/` is still today's page.
2. **The switch:** `/` becomes the new look, today's page moves to `/classic/` for a while, then goes. Whether 0.3.0
   itself also switches is the owner's call (`.claude/solo-questions.md` "Solo 8"); the default taken is no: the
   switch is its own release, right after 0.3.0, so a problem in one is easy to tell from the other.

## Where it stands (2026-12-18)

Every item of the audit (the 2026-12-17 page, ~90 gaps) is built, except DeArrow (not wanted). The stretch-7 page's
answers went out in 0.2.448 (w2, k2, t2, t3, p2, p4, i1) and 0.2.450 (n1: the TV app's channel keys, Record, the
phone's volume keys and mic, chapter sleep; n3: light themes, a TV's settings as cards, the Compact list, More on a
title's page, the passkey site lock). The TV app's next build carries n1's app half.

## A. Gaps still open before 0.3.0

| What today's page does | What the new look lacks | Where it's written | Size |
|---|---|---|---|
| Signs you in when signed out: first setup (`/api/auth/setup`), a TV's sign-in code (`/api/auth/tv-code`), passkey sign-in | Only username and password; Quick Connect throws (`lib/encore/session.ts`) | `tests/newlook_parity.json` "the new look opens signed in" | M |
| What happens as it starts: a new profile's first run (`POST /api/tv/profiles/start`), a TV locked to a kids profile goes back into it, Who's watching? at start, "the server can't be reached", the setup form | `features/who/who.tsx` only covers coming back after time away | `web-tv/app.js` boot (~1270), `Who.boot` | M |
| Plays in today's player when the app's "Play in the app's player" is off | `lib/encore/play.ts` and `screen.ts` still open today's `#/watch`, `#/play`, `#/from-phone` then | fork | M (or: the app's player always on after the switch) |
| A film's sound alone while a phone's screen is off (`WebSound.background`) | not built | `.claude/solo-questions.md` (Solo 7) | S–M |
| The APK's download in a browser (Account → the app) | updates go through the app's bridge; no browser download | `tests/newlook_parity.json` | S |
| Settings → Your other settings | still opens today's `#/account`: check nothing is left there, then remove the row | `app/settings/account.tsx` | S |
| (asked) Text only's 480p cap in the TV app's own player | only a browser's player is capped | Solo 8, p4 | S, an app build |

About two working stretches. **Proposed: 0.3.0 by Tuesday 2026-12-22.**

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

About one stretch. **Proposed: the switch on Wednesday 2026-12-23**, the day after 0.3.0.

## C. Then

- Today's page stays at `/classic/` until **Tuesday 2027-01-05** (two weeks; the yearly recap runs to 31 January
  in both looks), with "Today's page" in the new look's menu. Then it goes: `web-tv/app.js` and the parts of
  `web-shared/` only it uses, its checks, `test_newlook_parity.py`.
- `docs/encore-tv.md`'s "The new look" section is out of date (it still says many things "stay on today's page"):
  rewrite it at the switch.

## D. Not carried over (the owner's answers)

DeArrow; live chat in the TV's panel (n2, not now); the Roku (shelved); Live TV's Pick its guide… (gaps page d4);
a frame-rate setting and a lighter copy (a8); Home's Spotlight (the new look's own hero); the phone's cast queue
into the profile's queue (q1, leave); sound and caption looks kept per look (s5: after the switch only the new
look's count).

## E. Not sure yet

- The plan's §8 said the app's native controls (`ControlsStyle.kt`) retire; it's still a setting (0.2.432). Keep?
- The passkey for the app (`/api/passkey/app-cert`): today's Account has it; the new look's Passkeys card not yet
  checked against the app's case.
- No full pass of the new look on the onn box yet (step B8).
