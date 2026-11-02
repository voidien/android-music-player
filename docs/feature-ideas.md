# Feature ideas (2026-10-21)

Found while fixing the audit. Implemented ones are behind flags, switched on in Profiles & server → Server settings (were `ENCORE_FEATURES`, comma-separated,
server environment; off by default). Ranked by value/effort.

| # | Problem | Who benefits | Evidence from the code | Effort | Risk | Status |
|---|---|---|---|---|---|---|
| F-1 | Moving to Encore TV means re-following every channel by hand when you don't sign in to YouTube (or want Encore's own list); no way to take the list elsewhere | anyone starting with Encore TV | `tv_subscriptions` + `store.set_subscription` take one channel at a time; Google Takeout's `subscriptions.csv` has `Channel Id,Channel Url,Channel Title` | S | low (additive; capped at `MAX_SUBSCRIPTIONS`) | **built**, flag `tv_subs_import` |
| F-2 | Failed downloads (YouTube hiccup, disk briefly full) can only be redone song by song | everyone who downloads albums | `drawJobs` (web/app.js) shows "Failed: …" with no action; jobs already carry their track | S | low | **built**, flag `retry_downloads` |
| F-3 | No playback speed in Encore TV's browser player (talks, lectures, tutorials) | people watching long talks in a browser | `WebEngine` (web-tv/app.js) drives a plain `<video>`; the gear menu only has Quality | S | low (browser only; the Android app's player is untouched) | **built**, flag `tv_speed` |
| F-4 | Admins can't see who is filling the disk | the admin of a shared server | `downloads.added_by` + `size` exist in both libraries; the admin page shows only the total | S | low (admin-only, read-only) | **built**, flag `admin_storage` |
| F-5 | No "signed-in devices" list or "sign out everywhere else" | anyone who lost a phone | `sessions` stores `agent`, `created`, `last_seen` per token; only password changes end sessions | S | medium: touches sign-in (owner sign-off needed) | proposal |
| F-6 | Android crashes aren't seen by anyone | the admin, the maintainer | no crash handler in either app; `/api/errors` now exists (IMP-3) | S | low | proposal (tracker: IMP-3 plan) |
| F-7 | Accessibility: no `prefers-reduced-motion`, unchecked contrast/focus order/TalkBack | people with motion sensitivity, screen-reader users | `grep prefers-reduced-motion web*/` → nothing | S (motion) / M (audit) | low | proposal |
| F-8 | Encore TV playlists and Watch Later can't be exported | people leaving or backing up | `tv_playlists`, `tv_later` tables; no export route | S | low | proposal (same pattern as F-1's export) |
| F-9 | No backup of the server's database from the admin page | the admin | one SQLite file (`data/encore.db`), `sqlite3.backup` is in the standard library | S | medium: the file holds password hashes and YouTube cookies | proposal |
| F-10 | Speed for the Android TV app's own player | TV box / phone app users | `QualityMenu.kt`: "Media3's own menu behind that button (speed) isn't used" | M (Kotlin, no device to test here) | low | proposal |

## How to turn the built ones on

Profiles & server → Server settings → New features (0.2.79; before that `ENCORE_FEATURES=tv_subs_import,retry_downloads,tv_speed,admin_storage,tv_addons,tv_anime` in `.env`, copied to that page once; docker-compose passes it to
the server), then `docker compose up -d`. `/api/auth/state` lists the ones on (`features`); the pages show
them only then, and their routes answer 404 while off.

`tv_addons` (Encore TV movies and shows from each profile's own Stremio addon / AIOStreams): see `docs/encore-tv-addons.md`.
`tv_anime` (Encore TV's Anime tab: AniList charts, each profile's anime list, optional AniList sync; plays through `tv_addons`): see `docs/encore-tv-anime-plan.md`.
