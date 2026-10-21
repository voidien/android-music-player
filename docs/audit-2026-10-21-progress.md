# Audit 2026-10-21: progress

Source of truth: `docs/audit-2026-10-21.md`. One repo (`voidien/android-music-player`), apps: server, web, web-tv, android, android-tv.
Start: `8b477bf` on `ccr-f0bdb0e7-qlic9m` (all apps share it). Branches are local (`fix/…`, `improve/…`, `feat/…`), stacked in order onto
`ccr-f0bdb0e7-qlic9m`, which is the only branch pushed (owner's choice). Not merged into main / android-app (owner's choice).

Owner decisions (2026-10-21): I-3 keep the key, prepare only (blocked). I-4 apps refuse updates over http. I-12 leave as is.

## Tracker

| id | type | app/service | sev or value/effort | status | branch | notes |
|---|---|---|---|---|---|---|
| I-3 | issue | android | critical | blocked | – | owner: keep key for now; plan below |
| I-1 | issue | server (tv) | high | done | fix/I-1-bounded-threads | shared pools (app.BACKGROUND, tv.FEEDS/FANOUT/REFRESH); all instances: tv feed, recs, play_plan ranges, swr refresh, tv prefetch, tv/music like sync, save-as-I-play, music prefetch. Tests: audit_extra 'Subscriptions feed doesn't start a thread…' (10 threads, was 602); prlimit 300 probe: feed 200 (was 500) |
| I-2 | issue | server | high | done | (audit, `0a6b9d0`) | `audit_extra_test.py` "connection slots come back…" |
| C-1 | contract | server/android | low | done | fix/C-1-track-duration | Library.kt isTrack by id (tolerant); server already always int: test_normalize test_track_duration_is_always_a_number. Kotlin: CI build only |
| C-2 | contract | server | low | done | fix/C-1-track-duration | removed yt.liked_songs + fake; pyflakes, smoke_test |
| I-4 | issue | android, android-tv | med | todo | fix/I-4-https-updates | owner: refuse APK updates over http |
| I-5 | issue | server | med | todo | fix/I-5-redirect-checks | with IMP-4 |
| I-6 | issue | server | med | done | (audit, `0a6b9d0`) | `audit_extra_test.py` "settings … both stick" |
| I-7 | issue | server (music) | med | todo | fix/I-7-lyrics-cache | |
| I-8 | issue | server (tv) | med | todo | fix/I-8-cast-streams | |
| I-10 | issue | server | med | todo | – | deliberate; see options |
| I-9 | issue | server | low | todo | fix/low-server | |
| I-11 | issue | android-tv | low | todo | fix/I-11-I-14-media-controllers | |
| I-12 | issue | server | low | wont-fix | – | owner: leave as is (lockout by design) |
| I-13 | issue | server | low | todo | fix/low-server | |
| I-14 | issue | android | low | todo | fix/I-11-I-14-media-controllers | |
| I-15 | issue | server (tv) | low | todo | fix/low-server | |
| I-16 | issue | server (tv) | low | todo | fix/low-server | |
| I-17 | issue | server | low | todo | fix/low-server | |
| I-18 | issue | deploy/CI | low | todo | – | |
| IMP-1 | improvement | server | high/low | done | fix/I-1-bounded-threads | with I-1 |
| IMP-2 | improvement | android | high/med | blocked | – | = I-3 |
| IMP-3 | improvement | server, web | high/low | todo | improve/IMP-3-IMP-5-admin-health | |
| IMP-4 | improvement | server | med/low | todo | fix/I-5-redirect-checks | |
| IMP-5 | improvement | server, web | med/low | todo | improve/IMP-3-IMP-5-admin-health | |
| IMP-6 | improvement | android, android-tv | med/med | todo | – | large: plan only |
| IMP-7 | improvement | server | med/low | todo | improve/IMP-7-migrations | |
| IMP-8 | improvement | CI, android | low/low | in-progress | improve/IMP-8-ci-debug | CI assembleDebug added (pulled forward for checkpoints); R8: see plan |
| IMP-9 | improvement | server | low/low | done | fix/C-1-track-duration | = C-2 |
| G-1 | gap | android | – | todo | – | no SDK/emulator |
| G-2 | gap | deploy | – | todo | – | no Docker daemon |
| G-3 | gap | server | – | todo | – | YouTube etc. unreachable |
| G-4 | gap | deploy | – | todo | – | Tailscale proxy not run |
| G-5 | gap | web | – | todo | – | accessibility, RTL |
| G-6 | gap | android, web-tv | – | todo | – | dependency CVEs not scanned |
| G-7 | gap | all | – | todo | – | no analytics events |

## Checkpoints

| tier | SHA | result | notes |
|---|---|---|---|

## Blocked: decisions needed

## Deploy / merge order
