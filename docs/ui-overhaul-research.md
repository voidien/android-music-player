# A UI overhaul? What AIOStreams' new player does, and what Encore could take from it

Research and a plan only, for the owner to decide on (asked 2026-12-11: "I find Encore's UI kind of clunky… their
UI is nicer and smoother than ours"). Nothing here is built. Read from the AIOStreams source at v2.39.0 (main,
3c17e08, 2026-12-11), its changelog and its licences; Encore at 0.2.212.

## The short version

> **Decided 2026-12-11:** the owner chose to use AIOStreams' actual front-end code on Encore's own backend, taking on
> the AGPL-3.0, not a Jellyfin client, stream links kept on the server. The plan for that is **section 8**, approved
> the same day ("Approve. Let's make this a really nice UI but make it ours."). Step 1 went out in 0.2.213, step 2's first piece in 0.2.215. The
> options below are the research that led there.

- **What it is.** AIOStreams' player is a whole second app (`packages/web`) that speaks the **Jellyfin API**.
  AIOStreams' own server now serves that API, and the app works against any Jellyfin server too. The same app runs
  in a browser, inside an Android/Android TV app, inside a desktop app, and on LG and Samsung TVs. On Android and
  desktop, native video (ExoPlayer or libmpv) plays **underneath a see-through WebView**, so the web page draws
  every screen, the player's controls included.
- **Why it feels smoother** comes down to a few techniques, not a magic framework:
  - pages kept alive in a stack (Back is instant);
  - focus remembered per row and restored on Back;
  - rows that render only what's near the screen;
  - artwork shrunk to the screen's size in a background thread and kept on the device;
  - scrolling eased on the graphics card;
  - the next episode opened before it's needed.
- **Licence: AGPL-3.0** for AIOStreams, its UI kit, its apps and its Rust engine. The kit is itself built on
  Seanime's components, which are **GPL-3.0**. Their WebGPU player and their ASS subtitle renderer are **MIT**.
  - **Reading the code and borrowing ideas: free.**
  - **Copying their code into Encore: allowed, but Encore then becomes AGPL.** Anyone who uses your server, or
    gets one of your apps, must be able to get Encore's full source.
  - **A fork that only you use asks nothing of you.** Household members on their own profiles count as users,
    though: they'd need a source link. Section 4 covers that, what to scrub before sharing, AI disclosure, and
    Encore having no LICENSE.
  - The MIT parts can be used with just their notice.
- **My pick: option B, rebuild Encore TV's look and feel in place, borrowing their techniques (not their code).**
  - It's a single rewrite of how screens are drawn, done screen by screen. It starts with the pieces that make the
    most difference: Home rows, the details page, Back and focus, and the player's controls.
  - It keeps everything Encore does that AIOStreams doesn't, and it keeps your rule that stream links stay on the
    server.
  - It needs no change to Encore's licence.
  - If you'd like to try their app first, option D costs one setting and no code: point their app at your own
    AIOStreams.

## 1. AIOStreams and its Docker setup

- **Source:** github.com/Viren070/AIOStreams; the engine is at github.com/AIOStreams/engine. Version 2.39.0 came out
  on 2026-12-09. The full player first arrived in a browser in 2.38.0 (2026-11-14). 2.36.0 (October) added the
  episode list in the player and the choice of player engine on Android.
- **Docker:** one image, `ghcr.io/viren070/aiostreams:latest`. `compose.yaml` publishes port 3000, reads a `.env` and
  keeps `./data`.
  - The image builds the Node server, the setup site (`packages/frontend`) and the player app (`packages/web`).
  - It also downloads `aiostreams-engine`, a Rust program that streams torrents and Usenet releases. It's pinned to
    v1.2.9 and checked against its SHA-256 sums.
  - So **the container you already run serves the player too**, at its Jellyfin address (`…/jellyfin/…/web/`).
- **The packages:**

| Package | What it is | Size |
|---|---|---|
| `server`, `core` | Express server; the Stremio addon pipeline; **a Jellyfin-compatible API** (`routes/jellyfin`, ~11k lines) | large |
| `web` | the player app: React 19, TanStack Router + Query, Tailwind 3, motion, Lingui (27 languages) | ~74.6k lines, 151 `.tsx` files |
| `ui` | shared component kit (Radix, cva, embla…), taken from Seanime's | ~16.6k lines |
| `android` | Gradle app: the web app bundled in the APK, in a transparent WebView over ExoPlayer or libmpv | ~14.5k Kotlin + ~3.8k C/Rust |
| `desktop` | Rust (wry/tao, GTK 4): the same page over libmpv on Windows, macOS, Linux | — |
| `smart-tv` | the same page packaged for LG webOS (`.ipk`) and Samsung Tizen (`.wgt`) | manifests only |

For comparison, Encore TV's page is `web-tv/app.js` (10.6k lines, 760 KB, hand-written JavaScript, screens built as
HTML strings), `style.css` (1.3k lines) and `web-shared/` (~1.3k lines more). The Android app is ~8.1k lines of
Kotlin.

## 2. How their player app is built

### Screens and navigation
- **Routes** (`web/src/router.tsx`, hash history): Home, History, Downloads, Favourites, Live TV, Calendar, Settings,
  Search, Discover, an item's page, a person's page, and the player.
- **A stack of live pages** (`components/shell/page-stack.tsx`):
  - The last 4 pages and the last Home stay rendered; hidden ones are made `inert` and skipped by the browser
    (`content-visibility: hidden`).
  - Back shows the page that's already there, with its scroll and background, instead of rebuilding it. **This is
    most of the "smooth".**
- **One layout per kind of device** (`components/shell/layout.tsx`), written to `html[data-nav]`:
  - a TV gets a side rail that opens with names while focused, or tabs along the top;
  - a phone gets a bottom bar or a rail;
  - a computer gets a sidebar or top tabs.
  - On a TV the page is laid out 1280 px wide and scaled to fit (`lib/tv.ts`).
- **Moving between pages:**
  - phones get page slides and artwork morphs (View Transitions API, `lib/page-open.ts`);
  - Android gets the back-swipe "peek" of the page underneath;
  - both are off on TVs and when reduced motion is asked for.

### Remote, D-pad, keyboard, gamepad
- **Their own spatial focus engine** (`lib/input/focus.ts`, ~970 lines). Like Encore's `SpatialNav`, it works from
  on-screen positions. The extras:
  - Rows and boxes are marked with `data-nav-*` attributes (row, group, wrap, resume, enter/exit).
  - Re-entering a row resumes where you left it (`lastIn`, per group).
  - Off-screen cards are skipped without being measured (an IntersectionObserver marks them).
  - Moving into a row that's still loading waits for it (`navWait`).
- **Focus put back on Back** (`lib/input/return.ts`): before leaving a page it saves which card had focus (row and
  card). When the page comes back it finds that card again, retrying for up to 5 s while rows load. Dialogs give
  focus back to what opened them.
- **Named, rebindable actions** (`lib/input/actions.ts`, `dispatch.ts`):
  - Back = Escape / the remote's Back / gamepad B, plus the media keys.
  - Hold (500 ms) opens a card's menu.
  - Key repeats wait for the last frame to be drawn, so holding an arrow doesn't pile up.
  - TV key codes are covered (LG 461, Samsung 10009, media keys, channel up/down), and gamepads are read directly.
- **Scrolling** is eased with GPU transforms (`glide.ts`, 250 ms) rather than `scrollIntoView`.

### Looks
- Tailwind with a small set of colour tokens (`ui/theme.css`: violet accent, grey scale, 0.5 rem radius) and Inter.
  Users can pick an accent and add their own CSS or "community" themes.
- **One focus ring** for everything. Cards draw their own (3 px on a TV); the ring hides while you use a mouse or
  touch.
- **The background follows what's in focus:**
  - Home's hero rotates backdrops and plays the trailer.
  - Pages get a blurred "art wash" from the focused title's artwork.
- **Rows** (`components/media/media-row.tsx`):
  - Past 40 cards, only the 12 on each side of the view are rendered.
  - On TVs and phones a plain scroller is used. The carousel library is kept for mouse use only, because it
    "stutters on a TV's CPU".
  - Cards fade in one after another, with grey skeletons while loading.
- **Artwork:**
  - loaded only when within 300 px of the screen;
  - shrunk to the screen's pixels in a worker (OffscreenCanvas);
  - kept on the device (IndexedDB), along with the server's answers, so a page opens from what's kept and then
    freshens.
- **Ahead of time:** the next episode, a show's seasons and episodes, an item's versions and trailers are all asked
  for when focus lands on them.

### The item page and versions
- An item's page has backdrop, header, actions, seasons (posters with a sliding bar), episodes (windowed past 60),
  collection, cast, similar and trailers.
- Versions (`features/versions`): with one version it just plays. With several, the list appears after 350 ms; it
  has filters and badges, 40 at a time, searchable by resolution, encode, group and addon.

### The player
- **One controller** (`lib/playback/controller.ts`) over interchangeable engines:
  - In a browser: their **WebGPU decoder** (HEVC, Dolby Vision, TrueHD, DTS in a browser; MIT), then plain
    `<video>` + hls.js, then a server transcode where a real Jellyfin offers one.
  - In the apps: the native player through a message bridge.
  - An engine that can't play a file hands it to the next one at the same position.
- **Controls** (`features/player/controls.tsx`):
  - They hide after 5 s.
  - Seek with a strip of thumbnails you can scrub with the remote.
  - Track menus, the episode list inside the player, Up next, skip intro and credits (shown for 8 s), chapters
    with pictures.
  - Subtitle sync, a pause screen, a mini player that keeps playing over other pages, picture-in-picture,
    and a stats overlay (Playback, Frame timings, Cache, Tracks).
- **Failover:** 15 s of buffering counts as a failure. The version is reopened at the same point, and then the next
  untried version is played. On start, several versions are opened at once and the first ready one wins.
- **Subtitles:**
  - ASS through their JASSUB fork (MIT);
  - embedded tracks read in the page (MKV and MP4 parsers);
  - PGS decoded in a worker;
  - automatic sync.
- **Progress** goes to the server every 10 s (Jellyfin's session reports). Stops made while offline are queued.
- **Android:**
  - The page is **bundled in the APK** and talks to `window.aiostreamsApp`. ExoPlayer is used first and libmpv
    takes over if it fails.
  - Also: frame-rate matching, Watch Next row, media session and notification, PiP, gamepad buttons.
  - Their own native code: an upscaler, a stream cache, Dolby Vision, and libass drawn onto the video.

## 3. Licence: can we fork it or reuse parts?

| Part | Licence | What we may do |
|---|---|---|
| AIOStreams (server, `web`, `ui`, Android, desktop) | **AGPL-3.0-only** | read, learn, copy with obligations (below) |
| `ui` kit's origin: Seanime's components | **GPL-3.0** | already inside the AGPL work; same obligations |
| `aiostreams-engine` (Rust) | **AGPL-3.0** | same |
| `@aiostreams/webgpu-player` (fork of alchemyyy/WebGPU-Player) | **MIT** | use freely; keep the copyright notice |
| `@aiostreams/jassub` (fork of ThaUnknown/jassub) | **MIT** | use freely; keep the notice |
| AIOStreams/libs (their libmpv/FFmpeg builds) | MIT repo, but libmpv is GPL-2.0+ and their FFmpeg build is GPL-3.0 | a GPL binary: shipping it brings GPL duties |

**In plain words:**

- **Ideas, layouts, techniques and behaviour aren't covered by copyright.** We can study their code and rebuild the
  same things our own way with no obligations. That's what option B does.
- **Copying their code (or forking) is allowed, under the AGPL's conditions.** Whatever we combine with it becomes
  AGPL-3.0, and then:
  - Anyone who **uses the server over the network** (your household, anyone you give an account to) must be offered
    the complete source of the version running, including your changes (AGPL §13). A "Source" link pointing at
    the repo is the usual way.
  - Anyone who **gets an app** (the APK, the desktop app) must get the source too, or a written offer of it.
  - We must keep their copyright and licence notices, mark what we changed, and release our changes under the
    AGPL as well. We could never make Encore closed again.
  - Encore has **no licence file today**: it's yours alone. Copying any AGPL code makes the whole of Encore AGPL in
    practice. You'd be choosing to make Encore open source.
- **Using their app unmodified as a separate program** that talks to a server over an API (option D) puts no
  conditions on Encore. A program that only talks to another over the network isn't covered by that program's
  licence.
- **The MIT parts** can go into Encore as they are. Add the notice to the licences list, as `web-tv/vendor` already
  does for Shaka and the QR code library.

This is my reading of the licences, not legal advice.

## 4. Licensing and sharing: private now, maybe giving back later

Added at the owner's ask (2026-12-11): the plan is to run a fork privately on the homelab, perhaps share it later.
Not legal advice; for anything you'd publish, a short read of the AGPL's sections 4-6 and 13 (or an open-source
legal FAQ such as the FSF's) is worth the time.

### Running a fork privately: what the AGPL asks
- **Only you use it: no obligation.** The AGPL asks nothing of private use or private changes.
  - Its extra rule over the GPL (§13) applies only when **other people** use your **modified** version over a
    network.
  - Its GPL-like rules (§4-6) apply only when you **give copies to others** ("convey").
  - Nothing has to be published, and nothing goes to AIOStreams' authors.
- **One catch for Encore as it is used today: it isn't only you.** Your household has profiles, a kids profile,
  and their own phones and TVs.
  - **Other people using your modified fork over the network** are "users interacting remotely" (§13). The server
    must **offer them its source**: a "Source" link in Account → About pointing at a copy they can download is
    enough. It's an offer to them, not publishing to the world.
  - **Putting the app on someone else's phone** is giving them a copy. Their copy must come with the source, or
    a written offer of it. Your own devices don't count.
  - Within a household this is easy to meet, and in practice nobody checks. It's still the rule, so the plan is to
    meet it: the link, plus the licence and notices kept in the app.
- **Your own Encore code** (the parts you wrote, not copied): you can still use it however you like elsewhere. The
  AGPL only binds the combined fork when it's shared.

### What would need scrubbing before sharing Encore's code
A scan of the repo (2026-12-11; counts of files, values not printed):

| What | Where | Fix |
|---|---|---|
| **The phone app's release signing key** (`android/app/encore-release.jks`) | committed to the repo, and in every past commit | **Never publish it**: anyone with it can sign an "update" of your app. Move it out of the repo; if the repo is ever public, make a new key (a one-time reinstall of the phone app) |
| Tailnet name (`*.ts.net`, `van-buri`) | 23 files: `.env.example`, `README.md`, `AGENTS.md`, the Forgejo workflow, `android-tv/app/app-links.txt`, `MainActivity.kt`… | placeholders (`encore.example`) and settings |
| Public domain (`cosmicallyvoid.com`) and the server name `iota` | `docs/encore-tv.md`, `docs/handover.md` | reword or drop |
| Home paths (`/home/void`, `~/.config/encore`) | the Forgejo workflow, `README.md`, docs, `tools/publish_apk.sh`, `tools/roku_package.sh` | relative paths or `$HOME` |
| Your names and handle (`Voidien`, the GitHub/Forgejo account) | 9 files: `AGENTS.md`, the audits, `docs/failover.md`, `tools/check_synced.py`… | drop or a project name |
| IP addresses and network layout | `docs/vps/*` (WireGuard and Caddy examples), `docs/bandwidth.md`, `server/settings.py`, `server/bandwidth.py` | the WireGuard keys there are already placeholders; reword the rest |
| Git history | 419 commits carrying your e-mail as author, and 566 Claude session links in commit messages; the signing key and every older value above | **publish a fresh history** (one new first commit from a scrubbed copy). Cleaning the files alone leaves it all in the history |
| Notes about you and your household | `docs/handover.md`, `docs/encore-tv.md` and the decisions docs (your quotes, the box tests, the test profile, the VPS) | ship design notes without the diary, or leave `docs/` out |
| Settings data | `data/` (accounts, keys, tokens, the database) | already outside git: check the share with `git ls-files`, never copy a folder |

Nothing turned up that looks like a real API key or token in the code. The TMDB, Trakt, Real-Debrid and addon
keys live in the server's settings, not in git. Re-run the scan just before any share.

**Things that could cause legal trouble, and where Encore stands:**
- **Built-in sources of pirated material.** Encore ships none. Addons are what each user adds; the built-in addresses
  are the free IPTV lists (iptv-org), OpenSubtitles' addon and Real-Debrid's API. Keep it that way in anything
  shared: no default torrent or streaming addon, no IPTV list of paid channels.
- **Others' keys and trademarks.** Don't ship any service's API keys. Don't use YouTube's, Netflix's or another
  service's logos or names as Encore's look (the "Watch on other services" icons need a look before sharing).
- **YouTube downloading** (yt-dlp) is widely published, but it's against YouTube's terms. That's a risk for users'
  accounts, not a reason to hide it. Say it plainly in the README.
- **Licences of what's inside:** Shaka Player (Apache-2.0), the QR code library (MIT), Media3/ExoPlayer
  (Apache-2.0), yt-dlp (Unlicense), ytmusicapi (MIT). All of them can go into an AGPL project. Their notices stay.

### If you share it, or let others use it: what the AGPL then asks
1. **The whole fork is AGPL-3.0**, with your changes included. Add a `LICENSE` file (the AGPL text) and keep
   AIOStreams', Seanime's and the MIT parts' notices.
2. **Say what you changed**, with a date (§5a). A `NOTICE` or `CHANGES` file and the git history are enough.
3. **Source for every user:**
   - anyone who uses your server gets a source link (§13);
   - anyone who gets an app gets its source (§6);
   - "the source" means everything needed to build it: scripts and build files, but **not** signing keys or
     passwords.
4. **No extra conditions** on what others do with it. You can't add "no commercial use".
5. **No warranty** is given (the licence says so). It's your protection too.
6. **Credit in full:** keep their history and author names for anything taken from them. Jellyfin's rules for
   community projects are explicit that mangling history or passing others' code off as yours means a ban.

### AI-written code: their stance, and how to disclose
- **AIOStreams:** no written policy on AI-written contributions. There's no CONTRIBUTING file, AI policy or pull
  request template in the repo, and a search found none. The maintainer uses AI tools: the repo has its own
  `CLAUDE.md` ("guidance to Claude Code when working with code in this repository").
- **Jellyfin, whose API and community their player lives in, has a written policy** (jellyfin.org, "LLM/AI
  Policies"):
  - For **projects shared in their community**, a primarily LLM-developed project "should be **clearly marked as
    such**", and licences and full credit must be followed.
  - For **contributions to official Jellyfin projects**, "pure vibe coding will be rejected", and you must be able
    to explain and test every change yourself.
  - Pull request bodies, issues and comments must be in your own words, not LLM output.
  - Many other projects ask the same (disclose AI help; some refuse it outright).
- **Copyright on AI-written code is unsettled.** In the US, the Copyright Office's position is that material made by
  AI alone isn't protected, while a human's selection, arrangement and changes can be. Encore was written by Claude
  on your direction, so how much of it is "yours" to license is uncertain. It doesn't stop you sharing it under the
  AGPL. It's one more reason to disclose plainly.
- **How to disclose honestly:**
  - A short line at the top of the README, for example: "Encore is written mostly by an AI coding assistant
    (Anthropic's Claude, through Claude Code), directed, tested and reviewed by its owner. AIOStreams' parts are by
    their authors (see NOTICE)."
  - Keep the `Co-Authored-By: Claude` lines the commits already carry.
  - Anything sent upstream to AIOStreams: small and focused, tested, described in your own words, with the AI help
    stated in the pull request.

### Encore has no LICENSE file: what that means
- **Today it's "all rights reserved".** No one else may copy, change or share it, and nothing stops you combining
  it with anything.
- **Combining with MIT code** (WebGPU-Player, JASSUB): fine under any licence, now or later. Keep their notices.
- **Combining with AGPL code** (any AIOStreams code): fine for private use. The moment the combination is shared
  or used by others, it must be AGPL, so you'd be choosing the AGPL for Encore. You can still license your own
  Encore code under something else **separately**, apart from the fork.
- **If you never copy AIOStreams code** (options A, B, D, E), Encore stays yours to license as you like later:
  AGPL, MIT, or none.
- Whichever way, **add a LICENSE before any share**. Code shared without one can't legally be used by anyone, which
  defeats giving back.

## 5. Their UI and player next to Encore TV's

### Where theirs is better
- **Back and moving between pages.** Their pages stay alive and come back as they were. Encore rebuilds a page from
  HTML strings each time (273 `innerHTML` writes in `app.js`), then puts focus back by hand where it remembers to.
  This is the biggest felt difference.
- **Focus memory.** It's per row and works for every page by default. Encore's is added screen by screen.
- **Rows on weak boxes.** They render only near the screen, use no carousel library on a TV, scroll on the GPU,
  and use artwork sized to the screen and kept on the device. Encore renders whole rows and loads full-size
  posters.
- **One set of player controls everywhere.** Their page draws the controls over the native video on Android too.
  Encore has **two**:
  - the page's controls in a browser (`Controls`);
  - the app's own native controls (`ControlsStyle.kt`).
  Every player feature has to be built twice (as 0.2.211's Wrong episode? button just was), and the two look
  different.
- **A design system.** They have a few tokens, one focus ring, skeletons and consistent cards. Encore's look has
  grown feature by feature.
- **The player's extras:** scrub thumbnails, chapters with pictures, a mini player over the pages, a pause screen,
  a stats overlay with frame timings, and libmpv as a fallback engine on Android.
- **Engines:** in a browser, the WebGPU decoder plays HEVC, Dolby Vision and DTS where `<video>` can't. Encore
  sends those to the app or to borrowed AAC/Opus.
- **The page in the APK.** It opens instantly and offline, with no "Reload after a server update" (today's bug).
  The catch: every page change needs an app update.
- **Breadth:** LG and Samsung TVs, a desktop app, 27 languages, gamepads, watch together (Party).

### Where Encore's is better, or has what theirs lacks
- **Streams stay on the server.** Their player redirects the device **straight to the stream link** (302 to the
  debrid or addon address, `routes/jellyfin/playback.ts` `streamHandler`) unless AIOStreams' proxy is turned on.
  Encore relays everything (your standing rule). A fork or hybrid has to keep Encore's relay.
- **Everything that isn't movies and shows:**
  - YouTube (subscriptions, SponsorBlock, comments);
  - the music app;
  - Live TV with recordings and Record a series, from your own lists and Xtream;
  - the Anime tab with AniList, filler and arcs;
  - kids profiles with the gate, bedtime and asks;
  - PIN lock;
  - Real-Debrid Get it ready;
  - borrowed English audio and subtitles, OpenSubtitles fitted to the version;
  - Wrong episode? and the shift fixes;
  - Stats, Recap, alerts, Remind me;
  - Trakt, pairing a phone, Type with your phone, the phone remote's keys, Roku.

  Their app knows none of these. Their Live TV and calendar are simpler.
- **Your decisions so far:**
  - the TV's Size setting and no big focus preview (you turned it off: their Home hero is exactly that);
  - Hold OK menus;
  - the computer layout from the decisions pages.
- **One server, one deploy.** Encore's pages are served by your server and update with it. There's no app update
  for a page change.
- **Simplicity:** no build step, no npm tree, one language on the page. That has made changes fast. The cost is a
  760 KB file that's hard to keep consistent.

### What we'd lose or keep, by approach
- **Borrow techniques (B):** keeps everything, and your rules and decisions stand.
- **Fork their app (C):** we'd keep their polish. We'd have to rebuild every Encore-only feature in React, keep the
  relay, and take on the AGPL. We'd also be merging upstream changes for good.
- **Use their app beside Encore (D):** we keep Encore as it is and add a second app for movies and shows. Two apps,
  two sets of profiles, Continue watching and Trakt.

## 6. Options

Effort is in my working days, rough, for Encore TV's page and app (the music app aside).

### A. Polish what's there (~3-5 days)
- **What we'd do:**
  - a tidy pass on `style.css` (tokens, one focus ring, skeletons);
  - artwork at the screen's size;
  - row windowing;
  - focus remembered per row.
  - No change to how screens are drawn.
- **What you get:** less clunk on the TV, quickly.
- **Risks:** low. It won't give the instant Back.

### B. Rebuild Encore TV's front end in place, their techniques in our code (my pick; ~4-6 weeks, released in steps)
- **What we'd do**, each step its own release with its checks:
  1. **Foundations:**
     - design tokens and components (card, row, rail, sheet, menu, skeleton, focus ring);
     - a small render layer instead of `innerHTML` (keeping the no-build rule, e.g. `lit-html`, ~6 KB, vendored like
       Shaka, or our own);
     - the **page stack** (pages kept alive, Back instant);
     - focus saved and restored per page.
  2. **Home and rows:** windowed rows, artwork sized and kept on the device, data kept and freshened, prefetch on
     focus. Home's look redone (without the big preview you turned off).
  3. **The details page, seasons and episodes, Versions…**
  4. **One player UI:** the page draws the controls over the app's video too (a transparent WebView over ExoPlayer,
     as they do).
     - `ControlsStyle.kt` goes, and features are built once.
     - Then scrub thumbnails (ffmpeg on the server makes the strip), chapters, a pause screen, a mini player.
  5. **The rest** in order of use: Search, Library, Live and Guide, Anime, Account and admin, Kids.
- **What you get:** most of their smoothness and polish, all of Encore kept, your rules intact, no licence change.
- **Risks:**
  - It's a long rewrite of a large page. The existing ~800 page checks catch regressions, but they'll need
    updating as screens change.
  - Step 4 changes the app (a new app version), and native-controls habits change.
  - Mitigation: each step goes out on its own; the old screens stay until their new ones pass.

### C. Fork their app as Encore TV's front end (~3-4 months, then ongoing)
- **What we'd do:**
  - Run their `web` and `android` (and `ui`) against Encore. Encore's server would add a Jellyfin-compatible API,
    or the fork would be rewired to Encore's API.
  - Rebuild every Encore-only feature in React.
  - Keep the server relay for streams.
- **What you get:** their app as it is today, LG/Samsung/desktop for free, their future work if we keep merging.
- **Risks:**
  - The largest effort by far, and **Encore becomes AGPL** once anyone but you uses it or gets the app: a source
    link for your household, and the full section 4 duties if you ever share it.
  - It brings a React/rsbuild/pnpm toolchain and a Rust/NDK build for the app.
  - Upstream moves fast: 2.36 → 2.39 in two months, ~90k lines. Merging forever, or drifting away.
  - Their app assumes Jellyfin's model (users, libraries, sessions), and Encore's profiles, kids, PIN, pairing
    and alerts don't map onto it cleanly.

### D. A hybrid: their app for movies and shows, Encore for everything else (~0 days to try; ~2-3 weeks to join up)
- **What we'd do:**
  - **Try it today:** open your AIOStreams' Jellyfin address and its app, with no Encore change. Turn on AIOStreams'
    proxy so devices don't get the stream links.
  - **Joined up, if you like it:** a small Jellyfin-compatible API in Encore (sign-in as your Encore profile,
    Continue watching and progress from Encore's store, streams through Encore's relay). Their unchanged app then
    shows Encore's movies and shows and keeps Encore's history and Trakt in step. Encore's own app stays for
    YouTube, Live TV, Anime, kids and the rest.
- **What you get:** their player and UI for films and series, with little work and no licence change. They're
  separate programs.
- **Risks:**
  - Two apps on each TV, and features split between them: Wrong episode?, borrowed audio, kids rules and
    Get it ready wouldn't be in their app.
  - Kids profiles and PIN lock **wouldn't protect their app**.
  - Their releases could change what their app expects from a server.
  - Without the proxy, stream links reach devices.

### E. Borrow the MIT parts only (~1-2 weeks; combines with A or B)
- The WebGPU decoder for HEVC, Dolby Vision and DTS in a browser, and JASSUB for styled subtitles in a browser.
  Both are MIT; add their notices.
- **Risks:** WebGPU needs a recent Chrome or Edge and a decent graphics card; `<video>` stays the fallback. More
  code to keep up to date.

### My pick
**B**, started with its foundations step. Optionally, **D's "try it today"** this week: it costs nothing and tells
us which parts of their app you actually like, which then sets B's order. **E** can be added later as a browser
extra.
- C is the most work, ties Encore to the AGPL and to a fast-moving upstream, and drops much of what makes Encore
  yours.
- A alone won't fix the feel.

## 7. Questions for you (a decisions page when you're ready)
1. Which direction: A, B (my pick), C, D, or B with D's trial first?
2. What feels clunkiest to you? Back, rows scrolling, the details page, Versions…, or the player's controls? That
   sets B's order.
3. Is a new look welcome (their style: dark, art-washed backgrounds, a side rail), or the same look made
   smoother?
4. Is it OK for the app's player controls to become the page's (one set everywhere), with an app update?
5. Is open-sourcing Encore under the AGPL ever acceptable? Only C needs it, and only once others use or get the fork
   (section 4).

## 8. The direction chosen: AIOStreams' front end on Encore's own backend (approved 2026-12-11)

The owner, 2026-12-11: "I want to go with using or integrating AIOStreams' actual front-end code, and I'm okay with
Encore taking on their AGPL-3.0 license for that. Encore should still stay its own app, not a Jellyfin client. Keep
its own backend, and keep stream links on the server." This replaces my pick of B above.

### The idea in one paragraph
- **Take their app** (`packages/web`) and **its kit** (`packages/ui`): the shell, rail, page stack, focus engine,
  rows, cards, item page, Versions list and player.
- **Replace the one layer that talks to a server.** `src/lib/jellyfin/` is 13 files, ~2,800 lines. All of the app's
  requests go through it; 129 of its 335 files import from it, but only 2 touch the Jellyfin SDK itself.
  - Our own `src/lib/encore/` takes its place and asks **Encore's existing API** (`/api/tv/...`). Encore's server
    learns no Jellyfin protocol, and the app never speaks it.
  - The screens use Jellyfin's item format (`BaseItemDto`, 465 uses) as their in-memory shape. At first our layer
    turns Encore's answers into that shape, so their screens work unchanged. Later, screen by screen, it gives way
    to Encore's own types.
- **Streams stay on the server.** The player gets Encore's relay addresses (as the page and app do now). The 302 to
  a stream link exists only in AIOStreams' server, which we don't take.

### What it looks like when done
- **Encore TV's page** is the new app, served by your server as today: one deploy, no app update for a page change.
  - Its built files have content-hashed names, so a stale copy can't run (today's Reload bug can't come back).
  - It carries their feel: page stack, focus memory, rail, rows, hero, Versions…, player controls, mini player,
    chapters, scrub strip, stats overlay.
  - Every Encore feature is rebuilt in it. The defaults keep your decisions: no big focus preview (their Home hero
    becomes a setting, off), the TV's Size setting, and Hold OK menus (they have hold-Select too).
- **Encore TV's Android app** stays ours (alerts, kids asks, Type with your phone, Watch Next, frame rate, borrowed
  audio, the jump back).
  - It **learns their app bridge** (`window.aiostreamsApp`: `player-load/seek/set/stop…` in, `player-state/tracks…`
    out) over our ExoPlayer, under a see-through WebView, so the page draws the controls.
  - The native controls (`ControlsStyle.kt`) retire: player features get built once.
  - Their libmpv fallback could come later (their libs are GPL; fine under the AGPL).
- **The music app** (`web/`, `android/`) is untouched by this plan.
- **Browsers:** their engines come along. The WebGPU decoder (HEVC, Dolby Vision, DTS) is tried first, then
  `<video>` + hls.js, with our borrowed-audio path kept where needed.

### Keeping their history and credit (and upstream fixes)
- A **fork of AIOStreams on your Forgejo** with their full history. Encore's changes go on top, in our own commits,
  and their later fixes can be merged when wanted. Jellyfin's community rules (and plain fairness) ask for exactly
  this: credit in full, no mangled history.
- **Encore's repo** takes the fork's two packages in through a git subtree or submodule (I'd use a submodule:
  smaller, history stays in the fork). The server serves the built `dist/`.
- **Rebranded:**
  - Encore TV's name and logo replace theirs.
  - About and the licences page say "built on AIOStreams by Viren070 and contributors, whose interface is built on
    Seanime's", and link both.
  - Their usage statistics, community site, Weblate links and the Party relay's default go (or point at your
    server).

### Licence work (once, in the first step)
- `LICENSE` with the AGPL-3.0 at the top of Encore's repo, covering all of Encore (simplest and clearest).
- A `NOTICE` listing AIOStreams, Seanime, WebGPU-Player, JASSUB, Shaka, the QR code library and the rest, each with
  its licence.
- A **Source link** in Account → About for everyone using your server (§13), pointing at a source archive your
  server makes of the running version. It needs no public repo: household members download it from the server
  itself.
- The README line on AI help (section 4).
- Before any outside share (not needed for this plan): the scrub list in section 4, starting with moving the phone
  app's signing key out of the repo.

### Steps, each released on its own (effort in my working days, rough)
1. **Foundations (8-10 days).**
   - The fork, the Forgejo repo and the submodule; a build step (pnpm/rsbuild with Node from `encore-node`).
   - `lib/encore`: sign-in with Encore's session (passkey, PIN lock, Who's watching?), profile, flags. Their sign-in,
     server and Quick Connect pages go.
   - The licence files and the Source link.
   - The new page served at **`/next/`** beside today's: you try it on any device, today's page stays the default.
   - Checks: their vitest tests, a new Playwright suite for `/next/`, and `ci-full.sh` building it.
2. **Movies and shows (10-15 days).**
   - Home rows (Continue watching, Up next, your lists, Coming this week), Search, Discover, the item page with
     seasons and episodes, and Versions…
   - All of it from Encore's addon routes, with Encore's version details mapped onto their badges.
   - Wrong episode?, Remind me and Watched in their Hold menus.
3. **Their player on Encore's streams (10-15 days).**
   - In a browser: their controls, engines and subtitles (JASSUB, embedded tracks); Encore's relay, Up next, skip
     intro (Encore's sources), Still watching?, Sleep, progress to Encore's heartbeat, failover over Encore's
     versions.
   - In the app: the bridge over our ExoPlayer, a new app version, `ControlsStyle.kt` retired once the page's
     controls cover it.
4. **The rest of Encore TV, in the order you use it (6-10 weeks).**
   - Live TV with Guide, Discover and recordings; YouTube (subscriptions, SponsorBlock, comments); the Anime tab;
     Library.
   - Kids profiles and the gate; Account and admin (Server stats, addons, Profiles & server); alerts, Stats and
     Recap, pairing, Type with your phone, the phone remote, borrowed audio, Get it ready.
   - Each lands in `/next/` with its checks.
5. **The switch (2-3 days).** `/next/` becomes `/`, and today's page retires to `/classic/` for a while, then goes.
   Roku stays as it is (its own front end).

**In all:** about 3-4 months to the switch. The first thing you can try (step 2 on `/next/`) comes after ~4 weeks.

### Risks and how the plan meets them
- **Size:** two front ends live side by side for months. Mitigation: `/next/` is opt-in, and each step goes out
  through the full checks.
- **A new toolchain** (TypeScript, React, pnpm, rsbuild): a build before every release, and a bigger installer.
  Mitigation: the build runs in `ci-full.sh`, and `release.sh` packs only the built files.
- **Weak TV boxes:** React on an old WebView. They target Chrome 94+ and tuned for TVs. Our app needs Android 8
  (minSdk 26) with an updated WebView. Mitigation: a measured test on your box in step 2, before going further.
- **Upstream drift:** they move fast (2.36 → 2.39 in two months). Mitigation: merge their fixes only when wanted,
  and keep our changes inside `lib/encore` and new folders where possible, so merges stay small.
- **Encore's ~800 page checks** are for today's page. Mitigation: they keep guarding the old page until the
  switch; the new suite grows step by step.
- **The model mismatch** (Jellyfin's item shape against Encore's addons, YouTube and channels). Mitigation: the
  mapping is only for movies and shows; YouTube, Live TV and Anime get Encore's own types in new screens.

### The calls, answered (2026-12-11)
The owner approved the plan: "Approve. Let's make this a really nice UI but make it ours." For the rest I took the
picks below, and told the owner:
1. The order as planned.
2. `/next/` beside today's page until the switch.
3. **Encore's colours and identity** on their components: Encore's coral as the brand colour, Encore's logo and
   name, Encore's dark background. Their layout and motion stay.
4. Their Home hero off by default (the owner keeps the focus pane off today).
5. Our Android app, taught their bridge (step 3).

### Step 1, as built (0.2.213)
- The fork: `../encore-web` beside the Encore checkout, branch `encore` from their v2.39.0. Encore's build is
  `rsbuild build --env-mode encore` (`__ENCORE__`); its requests go to `src/lib/encore/router.ts`, which answers
  Jellyfin-shaped paths from Encore's `/api/...`. Anything not built yet answers 501.
- `tools/build_next.sh` builds it into `web-tv/next/` (served at `/next/`) and writes its source,
  `web-tv/next-source/` (Encore's changes as a diff). The installer copies both from the checkout, not inside itself.
- Encore is AGPL-3.0 now: `LICENSE`, `NOTICE`, and its source for anyone signed in (`/api/source`; Account →
  App & updates → Source code, and Settings → About in the new look).
- The old page's Account → App & updates → Encore TV's new look → Try it (browsers only until step 3).

### Step 2, first piece (0.2.215)
- Movies and shows from your addon at `/next/`: Home's rows (after Continue watching and Up next), each row a library
  with its genres, a title's page (cast, More like this, seasons, episodes, where you left off, Play or Resume),
  search, and Your list as the heart and the rail's Favourites. More routes in `router.ts`, ids in `map.ts`.
- Play opens today's player (`/#/play/a:<kind>:<id>`, with its Versions) until step 3 brings theirs.
- Hidden in Encore's build until built: Calendar, Activity, Playlists, Watch together, watched marks and ratings, the
  GPU player engine. Still to come in step 2: the Calendar (person pages came with 0.2.215).

### Step 2, second piece (0.2.217)
- Discover: TMDB as two more libraries, All movies (TMDB) and All shows (TMDB), browsed by TMDB's genres
  (`tmdbViews`, `tmdbPage` in `router.ts`; a page's start remembered, as Encore may leave some of TMDB's 20 out).
  Not on Home, whose rows stay your addon's (the owner's call 4).

### Favourites (0.2.218)
- The owner's answer on the decisions page (2026-12-11): "Let's create a favourites, and replace or shelve the rest".
  The heart keeps a title on Favourites, a list of its own on the server (`tv_favourites`; `GET`/`POST
  /api/tv/addon/favourites`), not Your list; the rail's Favourites shows it. Calendar, Activity, Playlists and Watch
  together stay shelved.
- Watched marks, the owner's other answer: per movie and episode on the server (`tv_marks`, `POST
  /api/tv/addon/watched`), sent to Trakt's history; the new look's tick, Mark watched up to here, a season's, a show's.
- Remind me (step 2's Hold menus): an episode not out yet has Remind me when it's out in its menu (Encore's
  reminders, `/Encore/Reminders` in `router.ts`, `lib/encore/remind.ts`). Wrong episode? waits for their player
  (step 3): it needs the version that played, and today's player has it under the picture.

### Step 3, first piece (0.2.238)
- The owner's go (the briefing, 2026-12-12). In a browser, movies and episodes play in their player through
  Encore's relay: Versions, subtitles, the heartbeat and where you stopped (docs/encore-tv.md "Step 3"). Next, in
  this order: Skip intro and Up next from Encore's sources, a browser's sound tracks (webaudio.py) and borrowed English,
  failover over Encore's versions, Get it ready and Wrong episode?, then the app's bridge. After step 3, the owner's
  order for step 4: the Anime page and YouTube, a bell with New for you, the admin pages, and the Calendar (i4).

### The calls as first asked
1. Approve this plan, or change its order (step 4's order especially).
2. The new page at `/next/` beside today's, or replace today's page at once? (I'd keep `/next/`.)
3. Their look as it is (violet accent, Inter, art-washed backgrounds, side rail), or Encore's colours on their
   components?
4. Their Home hero (big rotating backdrop with trailers): off by default, as you have the focus pane today?
5. The Android app: ours with their bridge (my pick), or their whole Android app with Encore's extras added?

## Sources
- AIOStreams source: github.com/Viren070/AIOStreams (v2.39.0, read at 3c17e08). Its `LICENSE` (AGPL-3.0), `CLAUDE.md`,
  `compose.yaml`, `Dockerfile`, `CHANGELOG.md`, `packages/desktop/THIRD-PARTY.md`, `packages/android/README.md`.
- Release notes: github.com/Viren070/AIOStreams/releases (v2.36.0); aiostreams.org/changelog/v2.38/ ("Live TV and a
  full player in your browser").
- Licences, from GitHub's repository data: AIOStreams/engine (AGPL-3.0), AIOStreams/webgpu-player (MIT),
  AIOStreams/jassub (MIT), alchemyyy/WebGPU-Player (MIT), ThaUnknown/jassub (MIT), AIOStreams/libs (MIT), and
  5rahim/seanime (GPL-3.0; credited in their Settings → About for the UI kit).
- AI policies: AIOStreams' repo (no CONTRIBUTING, AI policy or PR template; its own `CLAUDE.md`). Jellyfin's
  "LLM/AI Policies", jellyfin.org/docs/general/contributing/llm-policies/.
- The AGPL-3.0 text: gnu.org/licenses/agpl-3.0.html (§4-6 conveying, §13 remote network interaction).
- AI and copyright: US Copyright Office, "Copyright and Artificial Intelligence, Part 2: Copyrightability" (January
  2025), from memory, not fetched for this doc.
