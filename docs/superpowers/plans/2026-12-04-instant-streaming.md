# Instant Streaming (web) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the web app play any track on demand like Spotify — first tap starts in about a second, the queue keeps going, and recently streamed tracks stay reachable.

**Architecture:** A new same-origin proxy endpoint forwards the browser's `Range` header to the direct YouTube audio URL the server already resolves, so playback starts on the first chunk and seeking works; resolved URLs are cached for 30 minutes and refreshed once on `403`. The web player uses that endpoint, warms the next track ahead, and falls back to the existing `/api/stream/file` cache if the proxy fails. Search rows become playable and Home gains a "Recently played" shelf backed by localStorage.

**Tech Stack:** FastAPI + httpx (backend), Vue 3 + Pinia-less composables (frontend), Vitest, pytest.

**Spec:** `docs/features/streaming.md` (existing backend contract) plus the conversation summary: only web matters, mobile is out of scope.

## Global Constraints

- Desktop web only; no mobile nav/PWA work in this plan.
- Keep `/api/stream/file`, `/api/stream`, `/api/stream/prefetch` unchanged — the mobile contract depends on them.
- Never expose or persist the direct YouTube URL to the client.
- Streamed tracks are never written to the library.
- Download stays available as a secondary action.

## Review Focus

- A cold track resolving slowly must still start playback (no spinner forever) and must fall back once to the cached-file endpoint on error.
- Range requests (seek, resume) must reach YouTube and come back with `206` and `Content-Range`.
- An expired YouTube signature (`403`) must be retried once with a fresh URL, not surfaced as a failure.
- Repeat plays of the same track within 30 minutes must not re-run yt-dlp.
- A queue that mixes library tracks and streams must keep playing through to the end.

---

### Task 1: Direct-URL cache + proxy endpoint

**Files:**
- Create: `downtify/stream_proxy.py`
- Modify: `downtify/auth.py` (route table), `main.py` (router + state)
- Test: `tests/test_stream_proxy.py`

**Interfaces:**
- Produces: `DirectUrlCache.get(video_id, load, refresh=False) -> str`, `GET /api/stream/proxy?video_id=&duration=`, `GET /api/stream/warm?video_id=&duration=`
- Consumes: `downtify.stream.clean_video_id`, `stream_url_for_video`, `resolve_cookies_file`, `api._max_track_duration_seconds`

- [ ] Cache reuses a fresh URL, refreshes on demand, and coalesces concurrent loads.
- [ ] Proxy forwards `Range`/`Content-Range`/`Content-Type`, returns `StreamingResponse`.
- [ ] `403` from YouTube triggers exactly one refresh and retry.
- [ ] Bad id → `400`; unresolvable → `503`.

### Task 2: Web player uses the proxy

**Files:**
- Modify: `frontend/src/model/streamResolve.js`, `frontend/src/model/player.js`
- Test: `frontend/src/__tests__/streamProxy.test.js`

**Interfaces:**
- Produces: `resolveTrackUrl(track)` → proxy URL; `resolveCachedUrl(track)` → cached-file URL; `warmStreamUrl(song)` → fire-and-forget warm.
- Consumes: existing `resolveTrackUrl` call sites (`model/stream.js`, `model/player.js`).

- [ ] `resolveTrackUrl` returns `/api/stream/proxy?...`.
- [ ] On media `error`, a stream is retried once through `/api/stream/file`.
- [ ] Prefetch resolves the next track's proxy URL (no full-file download).

### Task 3: Search rows play

**Files:**
- Modify: `frontend/src/components/search/SongRow.vue`, `frontend/src/components/library/SongPlayCell.vue`, `frontend/src/views/SearchView.vue`
- Test: `frontend/src/__tests__/songRowPlay.test.js` (mount-free: props/wiring via composable test seams)

- [ ] The number cell becomes the play/pause control; clicking the row plays (never pauses).
- [ ] The whole result list is the queue, so playback continues past undownloaded rows.
- [ ] Download and "open source" stay secondary and do not trigger playback.

### Task 4: "Recently played" shelf

**Files:**
- Create: `frontend/src/model/recentTracks.js`
- Modify: `frontend/src/model/player.js`, `frontend/src/views/HomeView.vue`, `frontend/src/i18n/locales/*.js`
- Test: `frontend/src/__tests__/recentTracks.test.js`

- [ ] Every started track (library or stream) is remembered once, newest first, capped at 12.
- [ ] Home shows up to 8 rows; clicking replays from the library or re-streams by video id.
- [ ] A "Clear" action empties the shelf.

### Task 5: Verify on the live server

- [ ] Build + frontend tests + affected backend suites pass.
- [ ] Deploy, then measure: cold first byte, seek, next-track transition.
