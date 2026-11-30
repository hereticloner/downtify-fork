# Stats Last.fm Parity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship Last.fm-compatible six-range Stats behavior, a true all-time summary, complete range-scoped panels and a live deployment, while preserving Downtify's additive API and Technical Gazette identity.

**Architecture:** Add one shared stats-window resolver and an additive `period.range`/`period.trend` contract. Reuse the canonical listening store for all ranges, keep legacy all-time fields unchanged, and make the Vue view consume only matching period payloads. Later Last.fm report/browsing features remain explicit Phase 2–3 work.

**Tech Stack:** Python 3.14, SQLite, FastAPI, Vue 3, Vitest, VitePress

**Spec:** `docs/superpowers/specs/2026-11-30-stats-lastfm-parity-design.md`

## Global Constraints

- Ranges are exactly `7 / 30 / 90 / 180 / 365 days / All time`; `days=0` means All time and the UI defaults to All time.
- Every range-sensitive panel follows the selected range; only archive dates, imported-row count, backfill state, library size and likes remain global.
- Stats counts only canonical Downtify + Last.fm events; Spotify-only rows stay excluded and raw provider data stays untouched.
- Preserve existing API paths and response fields; additions are limited to `period.range` and `period.trend` plus non-breaking rank metadata.
- No schema migration, new dependency, new endpoint or live Last.fm API call from Stats GET.
- All time means complete stored history; finite windows are inclusive UTC calendar days.
- New Stats copy is English-only in `frontend/src/i18n/locales/en.js`; existing translations in the other seven locales remain unchanged and use the existing English fallback.
- Preserve Technical Gazette styling, accessibility and reduced-motion behavior; add no day picker, social, player or commerce features.

## Review Focus

- A 365-day selection must include today-364 through today; no oldest-day undercount.
- All-time totals/top/recent/duration/loved counts must equal the complete canonical history, while the monthly trend covers every stored month.
- A stale or mismatched `period.days`/`period.range` response must show a retryable range error, never mislabeled data.
- Distinct tracks with the same title but different albums must remain distinct; case-only artist variants must merge; equal counts must share rank.
- Older payloads without `period` must still render all-time fallbacks, while new English-only keys must fall back cleanly in the other seven locales.

---

### Task 1: Add the shared six-range/all-time window contract

**Files:**
- Create: `downtify/stats_window.py`
- Create: `tests/test_stats_window.py`
- Modify: `downtify/collections_api.py:341-449`
- Modify: `downtify/stats.py:313-448`
- Modify: `downtify/listening_history.py:355-724,726-890`
- Modify: `downtify/playback.py:369-401`
- Test: `tests/test_listening_stats_api.py`
- Test: `tests/test_api_stats.py`
- Test: `tests/test_playback.py`

**Interfaces:**
- Produces: `resolve_stats_days(value: int) -> int` accepting `{0,7,30,90,180,365}` and falling back to `30`.
- Produces: `stats_window_bounds(days: int, today: date | None = None) -> tuple[date | None, date]`; `days=0` returns `(None, today)`.
- Produces: `stats_range_name(days: int) -> str` returning `'all'` for `0`, otherwise `'days'`.
- Produces: `/api/stats` accepts `days=0|7|30|90|180|365`; `playback.period.days` is numeric and `playback.period.range` is additive.

- [ ] **Step 1: Write failing resolver tests**

Create `tests/test_stats_window.py` asserting all six accepted values, unknown fallback to 30, inclusive finite bounds and `(None, today)` for all-time.

- [ ] **Step 2: Run resolver tests and verify RED**

Run: `uv run --no-sync pytest -q tests/test_stats_window.py -v`
Expected: FAIL because `downtify.stats_window` does not exist.

- [ ] **Step 3: Implement the shared resolver**

Create `downtify/stats_window.py` with the three functions above. Use it in `collections_api.py`, `stats.py`, `listening_history.py` and `playback.py`; widen the FastAPI query to `ge=0, le=365` while keeping unknown-value fallback to 30. For `days=0`, omit the period date predicate so totals, top lists, recent, duration, patterns and loved/MBID counts use full history. Add `period.range` without changing existing fields.

- [ ] **Step 4: Add API/store regression tests**

Extend backend tests to request 180, 365 and 0; assert 365 includes the oldest day, all-time `period.total` equals top-level `total`, all-time top/recent lists match all-time fields, Spotify-only rows stay excluded and `period.range` is correct. Extend `PlaybackStore.summary` test for `days=0`.

- [ ] **Step 5: Run backend verification and confirm GREEN**

Run: `uv run --no-sync pytest -q tests/test_stats_window.py tests/test_listening_stats_api.py tests/test_api_stats.py tests/test_playback.py`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add downtify/stats_window.py downtify/collections_api.py downtify/stats.py downtify/listening_history.py downtify/playback.py tests/test_stats_window.py tests/test_listening_stats_api.py tests/test_api_stats.py tests/test_playback.py
git commit -m "feat(stats): support six ranges and all-time windows"
```

---

### Task 2: Add true finite-week and all-time-month trends

**Files:**
- Modify: `downtify/listening_history.py:369-377,451-459,637-669,705-715`
- Test: `tests/test_listening_stats_api.py`
- Test: `tests/test_listening_history.py`

**Interfaces:**
- Consumes: Task 1's `stats_window_bounds` and `stats_range_name`.
- Produces: `period.trend = {'granularity': 'week' | 'month', 'buckets': [{'start': str, 'end': str, 'count': int}]}`.
- Preserves: existing `period.weeks` and `profile.weeks` for legacy clients.

- [ ] **Step 1: Write failing trend tests**

Add fixtures spanning today-364, today-400 and the current month. Assert:

```python
finite = store.stats(user_id=1, days=365)['period']['trend']
assert finite['granularity'] == 'week'
assert sum(row['count'] for row in finite['buckets']) == 2
assert finite['buckets'][0]['start'] == (today - timedelta(days=364)).isoformat()

all_time = store.stats(user_id=1, days=0)['period']['trend']
assert all_time['granularity'] == 'month'
assert sum(row['count'] for row in all_time['buckets']) == 3
assert all_time['buckets'][0]['start'].endswith('-01')
assert all_time['buckets'][-1]['end'] == today.isoformat()
```

Include a Spotify-only row and assert it does not enter either trend.

- [ ] **Step 2: Run trend tests and verify RED**

Run: `uv run --no-sync pytest -q tests/test_listening_stats_api.py -k trend -v`
Expected: FAIL on missing `period.trend` or the 365 oldest-day undercount.

- [ ] **Step 3: Implement trend aggregation**

For finite windows, query daily counts from `window_start` (not the fixed today-363 cutoff) and keep consecutive seven-day buckets anchored at the window start. For all time, group canonical rows by UTC calendar month in SQL and build first-day/last-day bounds capped at today. Populate `period.trend`; keep legacy week fields unchanged.

- [ ] **Step 4: Run trend tests and confirm GREEN**

Run: `uv run --no-sync pytest -q tests/test_listening_stats_api.py tests/test_listening_history.py`
Expected: PASS, including sum-equals-total and boundary assertions.

- [ ] **Step 5: Commit**

```bash
git add downtify/listening_history.py tests/test_listening_stats_api.py tests/test_listening_history.py
git commit -m "feat(stats): add complete weekly and monthly trends"
```

---

### Task 3: Fix top-list identity and shared ranks

**Files:**
- Modify: `downtify/listening_history.py:387-429,509-554,791-801`
- Test: `tests/test_listening_stats_api.py`

**Interfaces:**
- Produces: top track/artist/album rows keep existing fields and add integer `rank`.
- Produces: tracks group by normalized artist + title + album; artists/albums group case-insensitively; ties share rank.

- [ ] **Step 1: Write failing ranking tests**

Insert rows for `Artist`/`artist`, the same artist/title under two albums, and equal-count items. Assert case variants merge, album-distinct tracks remain separate, counts are correct and equal counts have the same `rank`.

- [ ] **Step 2: Run ranking tests and verify RED**

Run: `uv run --no-sync pytest -q tests/test_listening_stats_api.py -k rank -v`
Expected: FAIL because rows lack `rank` or group by the wrong identity.

- [ ] **Step 3: Implement identity grouping and rank metadata**

Use a normalized SQL grouping expression for artist/title/album, `COUNT(*)` for plays and SQLite `RANK()` for shared ranks. Apply the same row shape to period and all-time top lists; keep deterministic secondary ordering. Update pattern-detail top lists to carry the same identity/rank contract where practical.

- [ ] **Step 4: Run ranking tests and confirm GREEN**

Run: `uv run --no-sync pytest -q tests/test_listening_stats_api.py tests/test_listening_history.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add downtify/listening_history.py tests/test_listening_stats_api.py
git commit -m "fix(stats): rank canonical track identity and ties"
```

---

### Task 4: Ship the six-range accessible Stats UI

**Files:**
- Modify: `frontend/src/model/stats.js`
- Modify: `frontend/src/views/StatsView.vue`
- Modify: `frontend/src/components/ui/UiSegmented.vue`
- Modify: `frontend/src/i18n/locales/en.js`
- Test: `frontend/src/__tests__/pageHeader.test.js`
- Test: `frontend/src/__tests__/statsPeriod.test.js`
- Test: `frontend/src/__tests__/statsLocale.test.js`
- Test: `frontend/src/__tests__/statsViewClientRender.test.js`

**Interfaces:**
- Consumes: Task 1's `period.days`/`period.range`, Task 2's `period.trend`, Task 3's `rank`.
- Produces: six-option selector with values `[7,30,90,180,365,0]`, default `0`, compact numeric labels and full English accessible labels.
- Produces: range-match guard and trend rendering with week/month granularity.

- [ ] **Step 1: Write failing frontend tests**

Add tests asserting: default `days=0`; `load()` sends `days=0`; six options render; selecting 180/365 sends the right value; `period.range`/`days` mismatch renders a retryable error; all-time monthly `period.trend` renders; shared `rank` values render unchanged; empty period copy appears; new English keys fall back when another locale is selected.

- [ ] **Step 2: Run frontend tests and verify RED**

Run: `npm --prefix frontend test -- src/__tests__/pageHeader.test.js src/__tests__/statsPeriod.test.js src/__tests__/statsLocale.test.js src/__tests__/statsViewClientRender.test.js`
Expected: FAIL on three-option/default/mismatch/trend behavior.

- [ ] **Step 3: Implement selector and view behavior**

Set `days` default to `0`; add six options using `shortLabel` for `7/30/90/180/365/All` and full `stats.period*`/`stats.allTime` labels for title/ARIA. Extend `UiSegmented` with roving tabindex and Arrow/Home/End selection. In StatsView, accept period data only when `period.days` and `period.range` match the selection; preserve all-time fallback only when `period` is absent. Prefer `period.trend`, label week/month correctly, use `row.rank`, remove the duplicate sidebar period-summary card and add range-aware empty/error copy.

- [ ] **Step 4: Add English-only locale keys and fallback test**

Add only to `en.js`: `period180`, `period365`, `emptyPeriod`, `trendWeekly`, `trendMonthly`, `trendFullHistory`, `rangeMismatch`, `rangeMismatchHint`. Keep existing keys/translations in the other seven locales unchanged. Update `statsLocale.test.js` so legacy keys remain required everywhere while new keys are required only in English and a functional test proves English fallback.

- [ ] **Step 5: Run frontend verification and confirm GREEN**

Run: `npm --prefix frontend test -- src/__tests__/pageHeader.test.js src/__tests__/statsPeriod.test.js src/__tests__/statsLocale.test.js src/__tests__/statsViewClientRender.test.js`
Expected: PASS.

Run: `npm --prefix frontend test && npm --prefix frontend run build`
Expected: PASS; production build succeeds.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/model/stats.js frontend/src/views/StatsView.vue frontend/src/components/ui/UiSegmented.vue frontend/src/i18n/locales/en.js frontend/src/__tests__/pageHeader.test.js frontend/src/__tests__/statsPeriod.test.js frontend/src/__tests__/statsLocale.test.js frontend/src/__tests__/statsViewClientRender.test.js
git commit -m "feat(stats): add six-range accessible profile"
```

---

### Task 5: Update Stats documentation and contracts

**Files:**
- Modify: `README.md`
- Modify: `docs/features/stats.md`
- Modify: `docs/api-reference.md:2113-2255`
- Test: `docs/.vitepress/tests/statsDocs.test.mjs`

**Interfaces:**
- Consumes: Phase 1 API/UI behavior from Tasks 1–4.
- Produces: docs for six ranges, `days=0`, `period.range`, `period.trend`, all-time monthly behavior, global metadata and English-only new copy.

- [ ] **Step 1: Update docs contract test first**

Assert both docs name all six ranges, `days=0`, `period.range`, `period.trend`, weekly finite/monthly all-time semantics and the global-vs-range field split. Assert new Stats copy is English-only with fallback rather than eight duplicated translations.

- [ ] **Step 2: Run docs test and verify RED**

Run: `npm --prefix docs test -- statsDocs.test.mjs`
Expected: FAIL on old three-range/four-week wording.

- [ ] **Step 3: Update README and reference docs**

Rewrite the Stats period/profile/trend/API sections. Keep source-filter, raw-data and compatibility guarantees. Document Phase 2–3 as planned follow-up work, not shipped behavior.

- [ ] **Step 4: Run docs verification and confirm GREEN**

Run: `npm --prefix docs test && npm --prefix docs run build`
Expected: PASS; dead links and anchors resolve.

- [ ] **Step 5: Commit**

```bash
git add README.md docs/features/stats.md docs/api-reference.md docs/.vitepress/tests/statsDocs.test.mjs
git commit -m "docs(stats): document Last.fm parity ranges and phases"
```

---

## Phase 1 release gate (controller, after task reviews)

- [ ] Run full Python suite, frontend suite/build, docs suite/build, Ruff and configured Prettier checks on the merged tree.
- [ ] Complete whole-branch review and fix any Critical/Important findings.
- [ ] Push `feat/collections` to GitHub and verify with `ls-remote`.
- [ ] Tag the current live image for rollback, deploy the verified HEAD and confirm `/` 200, health `ok` and port 8000.
- [ ] Exercise all six ranges against the live API/UI and confirm totals/top/trend change; All time matches the archive summary.
- [ ] Update vault records with the live commit and verification evidence.

## Phase 2 backlog — Last.fm reports and browsing

Each item is intentionally included in the program but gets its own implementation plan after Phase 1 ships.

- **Last.week / Last.month / Last.year cards:** calendar navigation, totals and top lists for each report.
- **Derived report facts:** growth versus prior period, average plays/day, longest streak, most active day and listening-time coverage.
- **Discovery metrics:** new artists/albums/tracks percentage and top-new items.
- **Comparison charts:** monthly and yearly current-versus-prior aggregates.
- **Pagination/show-more:** recent plays and top lists beyond the current 10/8/10 display caps.
- **Cached artwork:** artist/track images from existing caches only; Stats GET remains network-free.
- **Share/copy link:** range-preserving Stats URL and chart copy.

## Phase 3 backlog — optional metadata-driven parity

- **Loved tracks:** current loved list/sync only if a supported Last.fm credential flow is introduced; retain the existing loved-at-import counts.
- **Tags:** personal/global tag matrices only after a tag source exists.
- **Decade analysis:** release-year/decade aggregates only where metadata is available.
- **Listening fingerprint:** consistency, discovery, variety, concentration and replay rate using Downtify's own baseline, not unavailable global averages.
- **Detail pages:** artist/album/track play history and drill-downs.

## Explicit non-goals

Shoutbox, follows/following, neighbours, events, obsessions, leaderboards, recommendations, buy links, ads/Pro, playback controls, global mainstream/popularity score and artist-country maps.
