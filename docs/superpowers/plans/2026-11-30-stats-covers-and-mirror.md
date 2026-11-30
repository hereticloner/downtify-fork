# Stats covers and mirror restart — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native, single session). Steps use `- [ ]`.

**Goal:** Show artwork on every Stats track/album row, make them open the Album page, fix the resume card cover, and make the mirror container recoverable.

**Architecture:** Frontend-only artwork/navigation changes reusing the album index StatsView already loads; one shell fix in the mirror entrypoint; host cron for the mirror session.

**Spec:** `docs/superpowers/specs/2026-11-30-stats-covers-and-mirror-design.md`

## Global Constraints

- No new API, table, dependency or locale key.
- Covers resolve from the local library only; letter fallback stays.
- Existing ranges, payload fields and Technical Gazette styling unchanged.
- New copy (if any) English-only; reuse keys instead.

## Review Focus

- A track whose album is not in the library must still render (letter fallback).
- Two artists sharing an album title must get their own cover.
- A track with no album must not produce an empty `title` query.
- Recent rows filtered to canonical sources keep their artwork.
- The mirror entrypoint must survive two consecutive restarts.

---

### Task 1: Stats artwork and navigation

**Files:**
- Modify: `frontend/src/views/StatsView.vue` (hero 70-93, recent 197-235, top albums 276-314, top tracks 363-400, script 526-534/641-665)
- Test: `frontend/src/__tests__/pageHeader.test.js` (stats covers block, ~596-670)

**Interfaces:**
- Produces: `rowCover(row)` (string URL), `trackRoute(row)` (route object or null).
- Consumes: `coverByAlbum`, `albumKey`, `trackParts`.

- [ ] **Step 1: Write failing tests** — extend the existing stats artwork block:
  - top track hero, top-tracks row and recent row all contain the matched cover URL;
  - unmatched album still renders the initials fallback;
  - `RouterLink` stub emits `data-route` from `to`; assert top-track row and album tile carry `{name:'Album', query:{artist,title}}`, and an album-less track carries the Artist route.
- [ ] **Step 2: Run** `npm --prefix frontend test -- pageHeader` — expect FAIL (no cover in rows, no data-route).
- [ ] **Step 3: Implement** `rowCover`/`trackRoute`, add `CoverArt` thumbs (`size-10` rows, `size-16` hero), wrap rows/tiles in `RouterLink`, swap recent initials tile for `CoverArt`, heading → `t('stats.album')`.
- [ ] **Step 4: Run** `npm --prefix frontend test -- pageHeader` — PASS.
- [ ] **Step 5: Commit** `feat(stats): show artwork and link tracks and albums`.

### Task 2: Resume card cover

**Files:**
- Modify: `frontend/src/components/library/ResumeCard.vue:5-10`
- Test: create `frontend/src/__tests__/resumeCard.test.js`

- [ ] **Step 1: Write failing test** — render `ResumeCard` with a track that has `file` but no `cover`; expect `/cover?file=` with the encoded file. Second case: an explicit `cover` wins.
- [ ] **Step 2: Run** `npm --prefix frontend test -- resumeCard` — FAIL.
- [ ] **Step 3: Implement** `:src="item.track.cover || coverURL(item.track.file)"` with `coverURL` from `/src/lib/paths`.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `fix(home): show the resume track cover`.

### Task 3: Mirror restart and session

**Files:**
- Modify: `mirror/entrypoint.sh` (after `set -e`)
- Docs: `docs/features/spotify-mirror.md` (one line on the daily restart)
- Vault note: live rollout record

- [ ] **Step 1: Add cleanup** of `/run/pulse`, `/tmp/pulse-*`, `/root/.config/pulse/*-runtime` before starting PulseAudio, with the one-line why.
- [ ] **Step 2: Rebuild + restart twice on the host** — `docker compose build mirror && docker compose up -d mirror`, then `docker restart downtify-mirror-1`; both must log `ready, device_name=Downtify Mirror`.
- [ ] **Step 3: Confirm the device in Spotify** and one mirrored play succeeds (mirror log shows `playing`).
- [ ] **Step 4: Add host cron** `17 4 * * * docker restart downtify-mirror-1`.
- [ ] **Step 5: Commit** `fix(mirror): recover after container restarts`.

### Task 4: Verification and deploy

- [ ] `npm --prefix frontend test` and `npm --prefix frontend run build`.
- [ ] `uv run --no-sync pytest -q tests/test_api_stats.py tests/test_listening_stats_api.py` (unchanged backend, regression only).
- [ ] `npm --prefix docs test && npm --prefix docs run build`.
- [ ] Prettier/Ruff/diff checks; merge to `feat/collections`, push, deploy backend+frontend atomically; verify `/library/stats` 200 and the mirror device online.
