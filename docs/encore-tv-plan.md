# Encore TV: plan for the next features (2026-10-20)

Asked for, in the user's words: 4K / 60 fps with **hardware decoding only**; chapters on the seek bar;
preview pictures while scrubbing; live streams, a go-live indicator, and (admin only) watching channels
and recording them when they go live; on TV boxes: pause when the TV turns off, remote shortcuts, voice
search; layouts (Desktop, App, 10-foot, Compact list, Theater, Rows, Text-only); cast phone → TV;
queue / Watch Later and Continue watching. Standing rule: **as energy efficient as we can** — the server
does the polling and the heavy lifting, devices fetch only what's on screen, no background timers on
devices that aren't playing.

What the code does today (checked): `ytv.pick_formats` keeps H.264 only, one stream per height, the
highest bitrate (so 60 vs 30 fps is chance); the web page uses the browser's own `<video controls>`;
watch positions are in each device's localStorage; the Android app has Media3 1.8.0 without HLS;
the server image has ffmpeg; this sandbox's ffmpeg has libvpx-vp9 and AV1 encoders (test clips).

## Order, and why (reworked to save repeated work)

| Step | What | App update? |
|---|---|---|
| 1 ✓ | Record real YouTube data (`tools/record_tv_fixtures.py`, workflow "Record Encore TV fixtures") | no |
| 2 ✓ | Server + web: A (4K), B (own player controls, chapters, previews), D's layout system + 10-foot | no |
| 3 ✓ | Android in one pass: A (hardware decoding, 4K), B (time bar), C (remote, TV off, voice) | yes |
| 4 ✓ | F: positions on the server, Continue watching, queue, Watch Later | no |
| 5 ✓ | E: live streams, go-live indicator, admin live recording | yes (HLS) |
| 6 ✓ | G: cast phone → TV | yes |
| 7 ✓ | D's other layouts: Compact list, Theater, Rows, Text-only | no |

- 1 first: this sandbox can't reach YouTube; 4K formats, WebM headers, storyboards and live playlists
  are where hand-built guesses would mean rework.
- 2 together: they all rewrite the page and its CSS. 3 together: CI is the only Kotlin compiler, so one
  compile-fix loop and one app release instead of three; then a device checklist for the user.
- 4 before 6: casting hands over the position and queue. 7 last: Rows' shelves (Continue watching,
  Live now) and every screen exist by then.
- 5 deploys, 3 app releases (was 7 and 5).

---

## What the real capture showed (step 1, done; tests/fixtures/tv/README.md)
- 4K demo video: H.264 up to 1080p60, VP9 up to 2160p60, AV1 only in HDR10 (so: SDR AV1 is not
  everywhere), above 720p everything is 60 fps (no 1080p30). Ladder rungs must be (height, fps).
- WebM: Cues straight after Tracks, inside the first ~1.4 KB: the existing 16 KB head read works.
- Storyboards: WebP sheets, sb1 = 5×5 of 160×90, sb0 = 3×3 of 320×180, one URL per sheet.
- Live: HLS master with separate audio groups, 5 s TS segments, one-hour DVR window, URLs in path form.

## A. 4K / 60 fps, hardware decoding only

**Streams YouTube offers** (by yt-dlp format): H.264 MP4 up to 1080p (30 and 60 fps); **VP9 WebM** up to
4K/8K (30/60 fps, some HDR "VP9.2"); **AV1 MP4** up to 8K (some HDR). Most TV boxes decode VP9 in
hardware, newer ones AV1 too; H.264 everywhere.

**One codec per video, chosen by the device.** Players can't switch codec mid-video reliably, so the
manifest carries one codec family. The device says what its hardware decodes and how big its screen
is; the server builds the manifest for that.

1. **Device capabilities** (asked once, remembered; re-asked when the app updates):
   - Browser: `navigator.mediaCapabilities.decodingInfo({type: "media-source", video: {contentType,
     width, height, framerate, bitrate}})` for AV1, VP9, H.264 at 1080/1440/2160 × 30/60. Keep only
     answers with `supported && smooth && powerEfficient` (`powerEfficient` = hardware).
   - App: `MediaCodecList` → per codec, `MediaCodecInfo.isHardwareAccelerated` (Android 10+; older:
     not `OMX.google.*` / `c2.android.*`), `VideoCapabilities.areSizeAndRateSupported(w, h, fps)`.
     Also ExoPlayer is told to use hardware decoders only for video (custom `MediaCodecSelector`
     that filters out software decoders, falling back to software only if no hardware one exists for
     H.264, so a video always plays).
   - Screen cap: browser `screen.width × devicePixelRatio`; app `Display.getSupportedModes()` (the
     TV's real panel size, even when the box's UI runs at 1080p). Phone in portrait: the long side.
   - Sent as `/api/tv/play/<id>?caps=av1:2160p60,vp9:2160p60,h264:1080p60` (short, cacheable).
2. **Server** (`ytv.pick_formats` → per codec family, per height, per fps):
   - Keep a ladder per family: `{"h264": [...], "vp9": [...], "av1": [...]}`, each rung
     `(height, fps)`, highest bitrate per rung; skip HDR for now (see "Later").
   - `tv.play_plan`: pick the best family the device lists (AV1 > VP9 > H.264, by the highest rung
     it can play up to its cap; ties → the more efficient codec), rungs ≤ the cap. Audio: AAC for
     H.264 (old devices), Opus (WebM) for VP9/AV1 when the device takes it, else AAC.
   - Manifest key gains the family: `/api/tv/manifest/<id>.<family>.mpd`.
   - **WebM index (`dash.webm_ranges`)**: YouTube's DASH WebM files put the Cues near the start, so the
     same "read the first 16 KB" works: parse EBML → `Segment` → `SeekHead` → `Cues` offset/size, and
     `Initialization` = everything before the first `Cluster`. If Cues aren't in the head, read
     the range SeekHead points to (one extra small request), then cache.
   - 60 fps: rungs keep both 30 and 60 at a height when both exist; quality menu shows "1080p60".
   - The quality menu, the "Auto" choice and downloads learn the new rungs; downloads stay MP4
     (H.264 ≤1080p) plus an "original quality" option (VP9/AV1 in MKV/WebM) for admins.
3. **Bandwidth note** shown in the quality menu tooltip / docs: 4K VP9 is ~15-25 Mbit/s through the
   server. Fine at home; over Tailscale Funnel or a slow upload it may stall, so "Auto" starts at the
   connection's measured speed (shaka / ExoPlayer ABR do this already).
4. **Energy**: hardware decode only; never above the screen; "Auto" never picks a rung above the
   player's on-screen size (shaka `restrictToElementSize`, ExoPlayer `setViewportSizeToPhysicalDisplaySize`);
   sound-only in the background unchanged.

**Tests**: fixtures with VP9/AV1/60 fps formats in yt-dlp's shape; unit tests for the ladder and family
choice per capability set; `dash.webm_ranges` on real VP9 WebM made by ffmpeg (`-dash 1`); the browser
test plays a VP9 clip (Chromium has VP9/AV1) and checks the manifest has one family. Android: CI compile;
manual checklist (Shield / Chromecast / Fire TV: which family, 4K plays, no dropped frames).

## B. Web player controls, chapters on the seek bar, preview pictures

1. **Own controls on the web page** (replaces `<video controls>`): play/pause, seek bar, time, volume,
   quality, fullscreen, picture-in-picture; keyboard: space/k, j/l ±10 s, ←/→ ±5 s, 0-9 = 0-90 %,
   f, m. Hidden after 3 s of no input (no timers while hidden; one `pointermove` listener).
   SponsorBlock marks move onto this bar (the strip goes).
2. **Chapters**: the bar is cut into chapter pieces with small gaps; hovering/scrubbing shows the chapter
   title; "‹ chapter ›" buttons; the watch page's chapter chips stay. App: a custom Media3 `TimeBar`
   (extends `DefaultTimeBar`, draws the gaps) + chapter title in the scrub bubble.
3. **Preview pictures**: yt-dlp lists YouTube's storyboards as formats `sb0`…`sb3` (`ext` mhtml):
   sprite sheets (columns × rows of small frames) with `fragments` (one URL + duration per sheet).
   - Server: `/api/tv/storyboard/<id>` → `{width, height, columns, rows, interval, sheets: n}` (from the
     cached watch info, no extra YouTube call), and `/api/tv/storyboard/<id>/<n>.jpg` relayed through
     the image cache (disk-cached, so the second viewer costs nothing). Picks the ~160 px level (the
     TV gets the ~320 px one on a 10-foot layout).
   - Devices: nothing is fetched until you start scrubbing; then only the sheet for where you are
     (one sheet covers ~1-2 minutes of video at a few KB per frame). Text-only layout: off.
   - App: an `ImageView` above the time bar, `TimeBar.OnScrubListener` → crop the sheet bitmap.
     On TV: shown while holding ←/→ (Phase C).

**Tests**: fixture with storyboard formats; route tests; browser test scrubs and checks a sheet loads
only then; chapter gaps drawn; keyboard shortcuts.

## C. TV box: remote shortcuts, pause when the TV turns off, voice search

1. **Remote shortcuts** (video full screen, controls hidden; `MainActivity.dispatchKeyEvent`):
   ←/→ seek, faster the longer you hold (5 s, then 10 s, 30 s, 60 s steps; preview picture + time
   shown, the seek happens when you let go, so the stream isn't refetched per step);
   ↑ chapters list; ↓ / OK show the controls; 0-9 jump to 0-90 %; CHANNEL_UP/DOWN and MEDIA_NEXT/PREVIOUS
   next/previous video; INFO shows title/time. SponsorBlock's OK-to-skip keeps priority.
   Same keys on the web page in the 10-foot layout.
2. **Pause when the TV turns off** (no polling, all system broadcasts, in `PlaybackService`):
   - `ACTION_SCREEN_OFF` → pause, **TV boxes only** (on phones screen-off playback is a feature).
   - `AudioManager.ACTION_HDMI_AUDIO_PLUG` with state 0 (the TV went to standby or the cable was
     pulled) → pause; `ACTION_AUDIO_BECOMING_NOISY` is already handled.
   - `DisplayManager.DisplayListener`: the HDMI display going to `STATE_OFF` → pause.
   - Never resumes by itself (you might not be there). Setting to turn it off.
   - Caveat: boxes that ignore the TV's power state (no HDMI-CEC) can't know; "Still watching?" would
     cover those (not asked for yet).
3. **Voice search**: the remote's search/mic key (`KEYCODE_SEARCH`, `KEYCODE_VOICE_ASSIST` where the
   box passes it to the app) and a mic button in the search box (app only) open Android's speech
   prompt (`RecognizerIntent.ACTION_RECOGNIZE_SPEECH`: no microphone permission for the app, the
   mic is on only while the prompt is open) → the words go into the search box → results.
   Later, maybe: Google TV's global search ("search Encore TV for …") needs a search provider.

**Tests**: page-side via the fake bridge (voice result → search; key commands); the rest on a device
(manual checklist: each key, TV off via its own remote, HDMI unplug).

## D. Layouts

Per **device** (localStorage; a TV and a phone on the same profile differ), picked on the Account page
and from a quick menu; default by device: TV box → 10-foot, phone/tablet → App, computer → Desktop.

- Built as a `data-layout` attribute on `<body>` + CSS, with the same page code; only where the
  structure must differ do renderers branch (Rows shelves; Text-only skips `<img>` entirely so nothing
  is downloaded, not just hidden).
- **Desktop**: today's, tidied (side rail when wide). **App**: today's phone layout, bottom nav.
- **10-foot**: everything ~1.5× (rem scale), 5 % overscan-safe margins, a left rail instead of the top
  bar, 4-5 cards per row, big focus ring + slight zoom on the focused card, no hover-only buttons,
  menus as full-height side sheets, the player's controls big; works with SpatialNav.
- **Compact list**: rows with a small thumbnail, title, channel, date, length; most per screen.
- **Theater**: a featured video at the top of Home/For you/Subscriptions with big art, then large
  cards; dark, minimal chrome.
- **Rows**: horizontal shelves (Continue watching, New from subscriptions, For you, Live now, …) like
  streaming apps; ←/→ inside a shelf, ↑/↓ between shelves on a remote. Lazy: a shelf's images load
  when it scrolls into view.
- **Text-only / low data**: no thumbnails, avatars, previews or banner art; plain lists; the player
  defaults to "Auto, at most 480p" (changeable).

**Built later (0.2.120), the owner's picks from a brainstorm:** a focus pane on the 10-foot layout (the card you're on, big, at the top), backdrop + logo cards for movies and shows (Account → Card style), episode cards with S·E and time left, and a Spotlight banner on Home. See docs/encore-tv.md.

**Tests**: screenshots of each layout at phone/desktop/TV sizes (`TV_SHOTS`); no horizontal overflow;
D-pad reaches every control in 10-foot and Rows; Text-only makes no image requests.

## E. Live streams, go-live indicator, admin live watch + recording

1. **Playing live**: yt-dlp gives live videos as HLS (`m3u8`). The server relays it like DASH:
   - `/api/tv/live/<id>.m3u8` (master, rewritten), `/api/tv/live/<id>/<variant>.m3u8` (fetched from
     YouTube on each request, rewritten), segments `/api/tv/live/<id>/s?u=<url>&sig=<hmac>`: only
     URLs the server itself wrote can be fetched (HMAC with a server secret + `STREAM_HOSTS`), so it
     can't be used as an open proxy. Links refreshed when YouTube's expire (~6 h).
   - Browser: shaka plays HLS. App: add `media3-exoplayer-hls`. LIVE badge on the bar; "behind live"
     shows "Go live"; seeking back as far as YouTube's playlist allows.
   - Ended live → its replay plays as a normal video once YouTube has processed it.
2. **Go-live indicator** (server-side only; devices never poll):
   - The server already reads each followed channel's RSS feed for the feed page. A **live checker**
     thread reuses it every 10 min (staggered, cached; only channels someone follows): a new or
     scheduled ("upcoming") entry → one status check of that video (yt-dlp, `live_status`);
     scheduled streams are re-checked from 5 min before their start time; a live one every 10 min
     until it ends. YouTube-side subscriptions (signed-in) also give live status in their feed.
   - Shown as a red LIVE badge on cards and the channel, a "Live now" row on Home/Subscriptions, and
     "Live in 2 h" on scheduled ones. Pages pick it up when they load.
   - Phone/TV notifications: not now (would need the app to keep a connection or poll).
3. **Admin: watch channels and record when they go live**
   - Admin-only page "Live recording": add a channel (search or paste), per channel: quality (≤1080p
     default), keep the last N recordings / N days, on/off. `tv_live_watch` table; every route checks
     `is_admin`; others don't see the page or the list.
   - Watched channels are checked every 2-3 min (more often than the indicator, so recordings start
     on time), scheduled streams from 5 min before.
   - Recording: a new job type in the existing Downloader (`app="tv"`, kind "live"): yt-dlp with
     `live_from_start` (YouTube's DVR window) and `wait_for_video` for scheduled ones, best ≤ chosen
     height + audio, ffmpeg merge to MP4 (H.264) or MKV (VP9/AV1). Stops at the end, after 12 h,
     or when free disk drops under `MIN_FREE_GB`. Saved into the server library, so it plays like any
     download (also when YouTube is unreachable). A crash or restart resumes the watch, not the file
     (a stream interrupted is kept as part 1/part 2).
   - Admin sees running recordings with size/time and a Stop button; logs on failure.

**Tests**: fake HLS live in `mock_media.py` (a playlist that grows with time); rewrite + signature tests
(refuses unsigned or foreign URLs); the browser plays the fake live; live checker unit tests with a fake
clock (scheduled → live → ended); recording with a fake yt-dlp runner (start/stop/12 h/disk limit);
admin-only checks in `audit_test.py`.

## F. Continue watching, queue, Watch Later

1. **Positions on the server**: `tv_history` gets `position` and `duration`; the page sends the position
   on pause, on leaving the video, when the app goes to the background, and every 60 s while playing
   (not every 10 s: fewer writes). localStorage stays as the offline copy. Resume uses the newer of
   the two, so a video started on the phone continues on the TV.
2. **Continue watching**: a row on Home (and a shelf in Rows): history items between 30 s in and 20 s
   from the end, newest first, with a progress line on the thumbnail (also shown on every card you've
   started). Remove from the row = forget the position.
3. **Queue**: "Play next" / "Add to queue" in every video's menu; a queue panel on the watch page
   (reorder, remove, clear); kept per profile on the server (`tv_queue`) so it survives reloads and
   moves with casting. Autoplay plays the queue first, then "Up next".
4. **Watch Later**: a built-in Encore playlist (can't be deleted) + YouTube's own Watch Later
   (`:ytwatchlater`) for signed-in profiles, shown together like subscriptions (YouTube's read-only).

**Tests**: smoke (positions, newer wins, continue row rules, queue ops, limits); browser (resume on a
second context, queue panel, autoplay order).

## G. Cast phone → TV

Not Google Cast: that needs a registered receiver app and Google's libraries, and Encore TV isn't one.
Instead the Encore server is the go-between (works on any network the devices can already reach).

- **Screens**: Encore TV on a TV box (or any open Encore TV page that allows it) registers as a
  screen while it's open: one long-lived event stream (`/api/tv/screens/events`, server-sent events,
  a few bytes per minute while idle). Named after the device ("Living room TV").
- **Cast**: a cast button on the watch page/dock lists screens of **your profile**; sending = "play
  this video at this position with this queue". The TV plays it (full screen) and reports its state
  (only while it's being remote-controlled, every 5 s, and on changes).
- **Remote on the phone**: play/pause, seek (with preview pictures), next, the queue, TV volume
  (the box's media volume), "Stop casting" (optionally "continue here" on the phone at the same spot).
- **Energy**: the TV listens only while Encore TV is open or playing; the phone only while it's
  casting. Limitation: the TV app must be open (see the questions below).
- Other profiles: casting to someone else's screen needs a 6-digit code shown on the TV.

**Tests**: two browser contexts (one as the TV, with the fake bridge): list screens, cast, the TV plays
at the position, remote controls, stop; security: other profiles can't see or drive a screen without
the code (audit test).

---

## H. Audio tools: loudness, dialogue, night mode, per-show sound (planned 2026-11-03; built: page 0.2.107, app after it)

**Built as planned, with these details:**
- **Where the code is:**
  - Page: `Sound` and `WebFx` in web-tv/app.js.
  - App: `SoundDsp.kt` (the maths, unit-tested), `SoundAudio.kt` (`SoundProcessor` and `SoundSink`), `Sound.kt` (the state) and `SoundMenu.kt` (the list and Custom's bars).
  - Server: the profile setting `tv_sound`.
- **Custom:** the browser uses − / + steps; the app uses SeekBars moved with left and right. Both apply live; Done keeps the choice, and Flat sets everything back to 0.
- **Changing a choice while playing:** the app fades out for 10 ms and back in, so swapping filters makes no click.
- **Passthrough:** when a tool is switched on or off for a Dolby/DTS track this device can decode, the audio track type is switched off and back on 0.4 s later (`PlaybackService.soundRouting`), so the output decides again between decoding here and sending the sound on as it is.
- **YouTube:** its own per-video loudness value isn't available from yt-dlp, so it isn't used.


What it's for: dubs mixed quieter than the music, films whose speech is buried under effects, explosions that are much
louder than talking, and every show sitting at its own volume. The owner wants all four: a loudness normaliser,
dialogue boost, night mode, and per-show memory with a simple EQ.

**What the viewer gets.** A **Sound** button on the player for movies, episodes and YouTube videos. In the big
controls it shows the current choice ("Sound: Night"). It opens a list where each choice says what it does, like
Picture size does:
- **Off:** the file as it is (and Dolby/DTS goes to the TV or receiver untouched; see the catch below).
- **Even volume (normaliser):** keeps everything near one loudness. Quiet scenes and quiet dubs come up, and loud
  ones come down, slowly so it doesn't pump. The same level from one show or video to the next.
- **Clear dialogue:** voices brought forward. On 5.1 and 7.1 files the centre channel (where speech is) is turned up
  as it's mixed down; on stereo, a gentle lift where voices are (about 1–4 kHz) and less rumble.
- **Night:** loud moments squashed and quiet ones lifted, with voices kept clear, so nothing makes you reach for
  the remote. It's Even volume and Clear dialogue together, pushed harder.
- **Custom…:** sliders for Voices, Bass, Treble (−6 to +6 dB) and how much to even out the volume (off, a little,
  a lot).
- Remembered **per show or movie** on that device (`Titles.picks(...).sound`, like the audio track and picture
  size), with a default per profile (Account → Player). YouTube: one default for all videos, plus per channel later
  if wanted.

**How (TV app, Media3 1.8 / ExoPlayer, `PlaybackService.kt`).**
- The sound goes through ExoPlayer's own audio processors, inside the player, so it follows the video and
  background play, and doesn't depend on the TV box's own effects:
  - `DefaultRenderersFactory.buildAudioSink` returns a `DefaultAudioSink` with our processors.
  - Clear dialogue on surround: Media3's `ChannelMixingAudioProcessor` with a 5.1→stereo (or 5.1→5.1) matrix whose
    centre weight goes up (+3 to +9 dB) and the surrounds down a little.
  - Even volume and Night: a small compressor/limiter `AudioProcessor` of our own (RMS level over about 400 ms,
    gain changes eased over seconds, a hard limiter so nothing clips). Target about −16 LUFS short-term for Even
    volume, with harder settings for Night.
  - EQ: biquad filters in the same processor (a peak at about 2.5 kHz for voices, shelves for bass and treble).
  - Android's own `DynamicsProcessing` (API 28+, on the audio session) could do the compressor and EQ instead. But
    TV boxes differ in how well it works, so it's the fallback, not the plan.
- **The catch: passthrough.** Today a Dolby Digital+/Atmos/TrueHD/DTS track can be sent untouched (bitstreamed) to a TV
  or receiver that decodes it. Sound tools need the app to decode it itself, so with any tool on, Encore decodes
  (to PCM: stereo or 5.1) and Atmos height and lossless are lost. The Sound list says so on boxes that pass it
  through ("Turns off Dolby Atmos passthrough while on"). With Off, passthrough works as today.
- Switching takes effect in about a second: the player re-makes its audio output, with no reload of the video.
- The page and app talk like they do for audio tracks: the page hands `sound: {mode, voice, bass, treble, even}` over
  with the video. A change on the player goes back (`{type: "sound"}`) and is remembered for the show.

**How (browser player, `web-tv/app.js`).** Web Audio on the `<video>`: `MediaElementSource` → (a channel splitter
and merger for the centre on surround) → `BiquadFilter`s → `DynamicsCompressorNode` → gain → output. Same choices,
same memory. (Browsers only decode stereo or AAC 5.1 here anyway.)

**YouTube.** YouTube's own "loudness" value per video (the player data says how far above its target a video is)
can set a starting gain, so Even volume is right from the first second. That's the same idea as YouTube's stable
volume, but on our side.

**Not doing:** measuring a file's loudness on the server first. That would mean reading the file twice through your
debrid service, so the device does it as it plays instead.

**Tests:** the page side in `tv_web_test.mjs` (the Sound list, per-show memory, what's handed to the app, the Web
Audio graph made and its settings). The compressor and matrix maths as plain Kotlin functions, with unit tests run in
the app build (the first tests there: `testDebugUnitTest` in android-tv.yml).

**Order when it's built:** Sound button and memory, then Clear dialogue (the matrix: the biggest win for dubs), then
Even volume and Night (the compressor), then Custom with its EQ, then YouTube's loudness value.

## I. Roadmap from the owner's interview (2026-11-03), in this order

**Skipping, a standing rule.** Intros, recaps and credits get a Skip button, never an automatic skip unless the
profile turns that on. SponsorBlock's sponsor segments ("ads") are always skipped.

1. **Home you arrange, and new-episode alerts.**
   - **Built (0.2.110):** Home's rows are chosen and ordered by each profile with Edit Home, at the bottom of Home (not Account: the owner's choice). YouTube's rows come first by default.
   - The rows: one Continue watching across YouTube, movies, shows and anime (newest first); Live now and Coming up; New from your subscriptions; For you; Watch later; New episodes; Anime airing this week; Your library; Anime: plan to watch.
   - Saved as settings `tv_home` `[{id, on}]` (server/app.py `TV_HOME_ROWS`: known rows only, once each). A row the profile hasn't saved yet (a new one) shows at the end. Each row loads by itself; one that fails or is empty doesn't show.
   - **Alerts, built (0.2.111; the phone part needs the app update):** checked about every hour, quiet 22:00–08:00 (what came at night is told at the first check after 8); for followed shows, anime you're Watching, and YouTube channels you put a bell on (a Bell button next to Subscribe on a channel's page).
     - Server `alerts.py`: `GET /api/tv/alerts` (the last week's, each with "at", when Encore first saw it; table `tv_alerts`, 30 days), `POST /api/tv/alerts/seen`. The first look for a profile is quiet (what was out already is at 0). Collected at most every 10 minutes per profile; only catalog and episode lists from the addon, never a stream.
     - Page: the bell at the top (the TV rail's bottom, over Account) with how many are new since you last looked; New for you (#/alerts) lists them and clears the count; a "New for you" Home row (after YouTube's rows).
     - App, phones only (`Alerts.kt`, WorkManager): notifies what came after the last one it told; the first check on a phone tells nothing. A tap opens the episode, anime or video. Account → Alerts → Tell me on this phone (on by default; turning it on asks for the notification permission, or opens Android's settings for it).
     - Anime: an episode counts as out a week before AniList's next one airs (weekly shows), when it's past where you are.
   - Alerts: an Android notification from the Encore TV app on phones when a followed show, or an anime on the list (Watching), gets an episode. Tap it to play.
   - Also a "New" badge and row in the app.
2. **Up next card and sleep timer. Built (0.2.112; the app's card and fade need the app update).** Decided with the owner: Up next on episodes (at the credits) and YouTube (its last 10 s, only when something plays on by itself); with Autoplay off the card shows with no countdown; the timer's end pauses on a black screen (the TV's backlight off) rather than leaving Encore; set from the player and from the phone's remote.
   - **Up next card:** at the credits (from skip times; else the last 30 s), the next episode's picture and title, with Play now, Cancel, and a countdown (with Autoplay on: 10 s at first; since 0.2.205 Account → Next episode after, 30 s by default).
   - **Sleep timer:**
     - Stop at the end of this episode or video, or after 15 / 30 / 60 / 90 minutes. The sound fades out over the last 30 s.
     - Optionally let the TV sleep too, where the box allows.
3. **Skip intro for regular shows.**
   - Learned from your own skips: a skip forward early in an episode is remembered for that show.
   - Plus a community database of TV intro times where it has the show.
   - Always a button (see the standing rule).
4. **Kids profile.**
   - It must be attached to an adult profile. That adult controls its settings, and sees what it watched and its search history.
   - **Limits:**
     - An age-rating cap on movies, shows and anime (TMDB certifications; anything higher or unrated is hidden and won't play).
     - YouTube restricted mode, with no comments and no live chat.
     - A daily time limit; an adult's PIN gives more time.
   - A PIN is needed to leave it or to change anything.
5. **Trakt. Built (0.2.128–0.2.129; docs/encore-tv.md):** everything watched there, anime onto the Anime list, live
   progress, its kept places, How was it.
   - Live progress (scrobble) while watching.
   - "How was it?" 1-10 after a movie or a show's last episode, sent to Trakt, with Skip.
6. **Watch stats.**
   - Per profile: hours, top shows, genres, streaks, and a yearly recap.
   - Admins also see everyone's, on a household page.
7. **Collections and watch order.** TMDB collections in release order, with a story-order switch where known, and what you've seen ticked.
8. **Trailers on the title page.** A title's page plays its trailer muted behind the details after 2 s. Cards stay still.

Also: the owner hasn't tested TV remote navigation fully yet, and will report.

**The order now (the owner, 2026-11-03, after item 2):** these first, from the ease-of-use suggestions, then item 3 and the rest of the list:

1. **Built (0.2.114).** **Fall back to the next version** when one won't start: the next best (closest in quality and sound) by itself, saying so. The app plays it as usual (no fetching media on the server).
2. **Built (0.2.115; the app update).** **Match the TV's frame rate** for movies (24p on a 60 Hz TV judders): the app switches the TV's refresh rate while a film plays, where Android allows (11+). A setting: everything (the owner's default, YouTube too), movies & shows only, off. Playback holds until the TV has switched.
3. **Built (0.2.115).** **Sync nudges:** subtitles earlier / later in 0.25 s steps, remembered per version (the owner's choice: files are timed differently); audio delay for a receiver or Bluetooth that lags, remembered per device.
4. **Built (0.2.116).** **Skip intro for regular shows** (item 3 above). Decided: TheIntroDB, then IntroDB (asked from the device, as TheIntroDB's terms want); hand skips learned for every profile on the server; intro, recap and credits each a button by default; intros sent to TheIntroDB with the profile's own key, confirmed each time.
5. **Built (0.2.121).** **Type with your phone:** the phone's remote has a box that types onto the TV live; it pops up when the TV opens a text box; with none open it opens the TV's Search. A notification to type into while the phone controls the TV (docs/encore-tv.md).
6. **Built (0.2.123).** **A "Coming this week" row on Home:** followed shows' and Watching anime's episodes in the next 7 days, a day badge on each, plus Remind me on a show's or an anime's page (docs/encore-tv.md).

Not wanted: one search for everything. Not picked (for now): mark watched in bulk, What's new after an update, a problem report from the TV, measuring speed on the box. Then items 4–8.

**The UI audit's answers (the owner, 2026-11-06 evening; https://claude.ai/artifact/PTaAvN4PdpCni3NfEposzr, the audit
https://claude.ai/artifact/9kRPaaND4od9RLfKtRoc2a).** The plain bugs are released as they're fixed (0.2.162 on). The owner's
picks, in the order they're built (small first; each a release of its own):

1. **Built (0.2.165; the app update).** **Back hides the player's controls first** (Q11), then leaves the video. **Back from Live goes Home** (Q13), as from Movies and Shows.
2. **Built (0.2.166).** **"Can't reach your server"** (Q10): a strip at the top while it doesn't answer, with Try again, as music has.
3. **Built (0.2.167).** **A focus ring on computers, and light themes at 4.5:1** (Q9); a custom colour can't make the danger red unreadable.
4. **Built (0.2.168).** **One name for each thing** (Q12): the Library tab holds Your list (the watchlist, and anime's My list); music's Up next becomes Queue; For you and New for you stay.
5. **Built (0.2.169).** **A show's page: Resume S2 E5 (or Play S1 E1) at the top, and OK on an episode plays** (Q7): the version picked last time, or the best one; hold OK for Versions….
6. **Built (0.2.170).** **Live TV's Remind me:** hold OK on a programme in the Guide → Remind me; at its start a phone notification and a note on Encore TV with Watch now (it's in New for you too, like Coming this week's).
7. **Built (0.2.171).** **A show's audio and subtitle picks on the server, per profile** (Q14): picked on the TV, used on the phone too.
8. **Built (0.2.172).** **The phone remote** (Q8): Previous; the TV's subtitles and audio; arrows and OK for the TV's whole page.
9. **Built (0.2.173).** **Films keep playing as sound in a phone browser** (Q15) with the screen off, as YouTube videos do.
10. **Built (0.2.174; Record a series 0.2.183).** **Recording from the Guide** (every profile; kept 30 days unless kept; from 2 min before to 5 after, through the shared tuner; in Library), then **Record a series** (every new airing by name).
11. **Built (0.2.184).** **Pairing by a code or QR on the TV** (Q5): anyone signed in to this Encore controls that TV, whichever profile it's on (not guests).
12. **Built (0.2.185).** **A choice in Account on a computer** (Q3): the top pills and corner card, or a sidebar and a bottom player bar.
13. **Built (0.2.186).** **Music's queue on the server** (Q2), following you between devices as Encore TV's does; Continue here brings the whole queue.
14. **Built (0.2.190; TV app 1.0.191, music app 1.0.98: published one at a time, the owner's pick 2026-11-07).** **Both Android apps on SDK 36** (Q6), with predictive back; not tried on the owner's phone or the box before.
15. **Built (0.2.191; TV app 1.0.192, music app 1.0.99), with the player's controls as tonal buttons (the owner's pick, 2026-11-07).** **Material 3 for the apps' own parts** (Q4): notifications, settings and the player's controls; the pages keep Encore's look. As written: the Material Components library, Material 3 dark themes from Encore's red on its near-black (not the wallpaper's colours), every native dialog a Material 3 one (still at once, its focused row as plain as before), the notifications in Encore's red; the player's own drawn controls kept as they are (their bold focus disc: the QA report's m4).
16. **Built (0.2.192; TV app 1.0.193, music app 1.0.100).** **Two apps, one player underneath** (Q1): the player, its session and notification, next and previous via the page, casting's stand-in and the stuck-loading restart one copy in `android-shared/player`, the music app on media3 1.8.0.
17. **Built (guide coverage 0.2.187, pick a channel's guide by hand 0.2.188, what went wrong this week 0.2.189 in the overnight work, out as 0.2.185; notes over the video: the page in 0.2.185, only playback notes 0.2.188, the app 1.0.190).** **The ideas, all five** (Record a series is in 10).

Held: Xtream movies and series, until the owner has tried the new guide. Box checks: when the owner has signed the box
into the test profile before a stretch (no password kept).

**Live Updates on a phone (the owner, 2026-12-19: "Yes please" to adding them to the plan).** Android 16's promoted
ongoing notifications (the status bar's chip, `Notification.ProgressStyle`'s segmented bar) for a job a person started
that has an end. Phones only (a TV has no status bar); both apps already build for SDK 36. The work runs on the server,
so while a job runs the phone asks it every few seconds and stops when it ends (today's `Alerts.kt` asks hourly: far too
slow). Before Android 16 it's an ordinary progress notification. Needs a TV app build, published only with the owner's OK.
Not for playback, casting or the remote (Android leaves media out), nor alerts or Remind me (they aren't ongoing).

1. **Built in 0.3.3 (app 1.0.203): docs/encore-tv.md "Get it ready on the phone, as it happens".** **Get it ready (Real-Debrid)** as a Live Update on every phone signed in to the profile that
   asked, wherever it was asked (the TV, a computer or the phone; the owner, 2026-12-19: "even when asked … from my
   TV"): Asked, then On Real-Debrid with its % and time left (`server/debrid.py` has both, and Waiting for a slot), then
   Ready with Play (it opens the title's page at that version), or Failed saying why. Titles and progress only: no
   links or Real-Debrid details reach the notification ("Streams only from the server"). Asked on the phone, it shows
   at once. **Asked elsewhere: a push through the owner's ntfy** (the owner, 2026-12-19: "I do have a push service,
   ntfy"), by UnifiedPush: the app registers with the phone's ntfy app, which gives it an address; the app hands that
   to the Encore server (per phone, per profile); when a job starts, the server POSTs a bare nudge there (no title, no
   Real-Debrid details: only "ask me"), ntfy wakes the app, and the app asks the server what's running and follows it
   live. Encore never needs the ntfy server's address (the phone's ntfy app has it), only to be able to reach it. The
   owner's ntfy is public (Funnel) and signed-in only, so anyone may not post to push topics: Encore posts as the
   `encore-push` account (write-only to `up*`, made 2026-12-19), its token a server-wide setting (`settings.py`,
   Profiles & server), sent as `Authorization: Bearer`. A
   phone without ntfy notices at its next check, every 15 minutes (Android's shortest repeat, as `KidAsks.kt`); a job
   done before that is told as Ready.
2. **Maybe, second.** **A recording** (Record in the Guide, or Record what's on now): a chip "● REC, 23 min left" for
   its programme's time, a tap opens Library → Recordings. Not for Record a series (many airings, not one job).

## Later / not planned now
HDR (VP9.2/AV1 HDR on HDR TVs: needs per-display HDR checks); auto frame rate;
captions; Return YouTube Dislike / DeArrow; Android TV home-screen rows; Google TV global search;
casting from the official YouTube phone app (its "Link with TV code" protocol is undocumented).

### Comments: replies per comment, and liking comments (future, decided to leave for now)
Today (Encore 0.2.55) OK on a comment opens its replies (up to 10), and comments can't be liked.
yt-dlp can't ask for one comment's replies, so the server fetches the replies of a whole page of 40
comments at once (slow the first time, then cached), and it doesn't give the token a like needs.
SmartTube (yuliskov/SmartTube, `CommentsController`; yuliskov/MediaServiceCore, `youtubeapi/comments`)
talks to YouTube's InnerTube API itself instead:
- comments: `POST /youtubei/v1/next` with a continuation key; each comment carries its own "nested
  comments key", so a comment's replies are one request, paged the same way as the comments;
- like / unlike / dislike: `POST /youtubei/v1/comment/perform_comment_action` with the like params that
  came with that comment (signed-in request); the screen updates at once, and an error is shown
  without undoing it;
- on the TV: a dialog next to the video (the video shrinks into the rest, as Encore TV's side panel
  does), OK on a comment opens its replies in a nested dialog, long-press OK likes it.
To do it here: a server-side client for `next` and `perform_comment_action` (with the cookie, in
`server/ytv.py`), keeping each comment's reply key and like params with the comment; then Encore TV's
panel: long-press OK to like (a heart that fills in), replies paged under the comment. It can't be
tested against live YouTube from the build machine, so it needs trying on the TV and the fake provider
only covers the plumbing.

### Chromecast limits (lifted in Encore 0.2.58, written without a Chromecast to try them on)
The owner has no Chromecast, so none of this has run on a real one; it is covered by the fake bridge in
`tests/tv_web_test.mjs` and compiles. If something misbehaves on a real device, start here:
- the queue: Encore TV's app sends the video plus the next 3 as a Cast queue (`queueLoad`, signed `/api/cast/` links),
  tops it up as it moves on (`queueAppendItem`), and the page follows the Chromecast's own "now playing"
  (the `url` in its state events). The app can be closed and the Chromecast still moves on;
- subtitles: the cast link lists the video's captions (signed WebVTT, CORS) and the app sets them as text tracks;
  the remote page's Subtitles button picks one (off by default);
- SponsorBlock: segments set to skip automatically are jumped over by the page (while the app is open, as it
  watches the Chromecast's time); Undo goes back;
- still not: live streams, and the music app's Chromecast queue (it still needs the app open to move on).

## Answers (2026-10-20)
1. Live recordings: **admins only** for now.
2. Cast: **the TV app has to be open** (no background connection).
3. Cast: **only to your own profile's screens** (no TV codes).
