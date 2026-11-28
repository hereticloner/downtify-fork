# Stats Selected Period Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every range-sensitive Stats panel use the selected 7/30/90-day UTC window while preserving existing all-time API fields.

**Architecture:** Extend the existing `playback.period` object with selected-window aggregates. Keep top-level all-time fields unchanged for Home and API compatibility. StatsView reads the new period fields with fallbacks for older payloads.

**Tech Stack:** Python 3.14, SQLite, FastAPI, Vue 3, Vitest, VitePress

**Spec:** `docs/superpowers/specs/2026-11-28-stats-selected-period-design.md`

## Global Constraints

- Stats counts only canonical Downtify + Last.fm events; Spotify-only rows stay excluded.
- Preserve existing API paths and response fields; additions are limited to `playback.period`.
- Preserve Technical Gazette styling, eight locales and existing accessibility behavior.
- No schema, raw-data, retention, dependency or source-priority changes.
- Selected windows are inclusive UTC calendar days: today and the preceding `days - 1` days.
- Use the existing project conventions and keep all-time archive/import metadata global.

## Review Focus

- Older server payloads without the new `playback.period` lists must still render through all-time fallbacks.
- An empty selected period must show zero/empty states without `undefined` or invented rows.
- Window boundaries must include today and exclude day `days`; partial final weeks must sum exactly to the period total.
- Spotify-only canonical rows must never enter period totals, top lists, recent plays or weekly counts.
- Existing all-time `total`, `top_tracks`, `recent` and `profile` values must remain unchanged for Home and API clients.

---

### Task 1: Add selected-period aggregates to the Stats API

**Files:**
- Modify: `downtify/listening_history.py:355-634`
- Test: `tests/test_listening_stats_api.py`

**Interfaces:**
- Consumes: `ListeningStore.stats(user_id=0, recent_limit=400, *, days=30)`.
- Produces: `stats['period']` keeps `days`, `total`, `by_source` and adds `unique`, `top_tracks`, `top_artists`, `top_albums`, `recent`, `weeks` with the same row shapes as their all-time counterparts.

- [ ] **Step 1: Write the failing backend test**

Add `test_stats_period_aggregates_selected_window` to `tests/test_listening_stats_api.py`. Create four canonical events relative to today: Last.fm 40 days ago, Last.fm 20 days ago, Downtify 1 day ago and Spotify today. Assert:

```python
seven = store.stats(user_id=1, days=7)
assert seven['total'] == 3
assert seven['period']['total'] == 1
assert seven['period']['unique'] == {'tracks': 1, 'artists': 1, 'albums': 1}
assert seven['period']['top_tracks'][0]['title'] == 'Recent Track'
assert seven['period']['top_artists'] == [{'artist': 'Recent Artist', 'count': 1}]
assert seven['period']['top_albums'] == [
    {'album': 'Recent Album', 'artist': 'Recent Artist', 'count': 1}
]
assert [row['title'] for row in seven['period']['recent']] == ['Recent Track']
assert len(seven['period']['weeks']) == 1
assert sum(row['count'] for row in seven['period']['weeks']) == 1

thirty = store.stats(user_id=1, days=30)['period']
assert thirty['total'] == 2
assert thirty['unique'] == {'tracks': 2, 'artists': 2, 'albums': 2}
assert len(thirty['weeks']) == 5
assert sum(row['count'] for row in thirty['weeks']) == 2
assert thirty['weeks'][0]['start'] == (today - timedelta(days=29)).isoformat()
assert thirty['weeks'][-1]['end'] == today.isoformat()

assert {row['title'] for row in seven['top_tracks']} == {
    'Old Track', 'Medium Track', 'Recent Track'
}
assert len(seven['recent']) == 3
```

- [ ] **Step 2: Run the test and verify RED**

Run: `uv run --no-sync pytest -q tests/test_listening_stats_api.py::test_stats_period_aggregates_selected_window -v`
Expected: FAIL on missing `period.unique` or missing period top/recent/week fields.

- [ ] **Step 3: Implement the additive period fields**

In `ListeningStore.stats`, reuse `period_where`, `period_args`, `window_start`, `window_end`, `daily` and the already-computed period `unique` result. Add period-scoped top-track, top-artist, top-album and recent queries with the existing limits and row shapes. Build `period_weeks` as consecutive seven-day buckets anchored at `window_start`, ending at `today`; the last bucket may be partial. Return the new fields inside `period` without changing any existing top-level/profile query or value.

- [ ] **Step 4: Run the backend tests and verify GREEN**

Run: `uv run --no-sync pytest -q tests/test_listening_stats_api.py tests/test_api_stats.py`
Expected: PASS, including the new selected-window test and existing all-time/source-filter contracts.

- [ ] **Step 5: Commit**

```bash
git add downtify/listening_history.py tests/test_listening_stats_api.py
git commit -m "feat(stats): add selected-period aggregates"
```

---

### Task 2: Make StatsView use the selected period everywhere

**Files:**
- Modify: `frontend/src/views/StatsView.vue`
- Test: `frontend/src/__tests__/pageHeader.test.js`

**Interfaces:**
- Consumes: Task 1's `playback.period.unique`, `top_tracks`, `top_artists`, `top_albums`, `recent` and `weeks`.
- Produces: StatsView range-sensitive panels render the selected period; older payloads fall back to existing all-time fields.

- [ ] **Step 1: Write the failing frontend test**

Add `renders selected-period aggregates across Stats panels` to `frontend/src/__tests__/pageHeader.test.js`. After `load()`, replace `stats.value.playback.period` with a 7-day fixture containing total `2`, unique counts, `Period Track`, `Period Artist`, `Period Album`, one period recent row and one week bucket. Render `StatsView` and assert the period values appear, the all-time `Artist - Track`/`Album` rows do not appear, the recent header shows `2`, and the selected 7-day label replaces the range-sensitive “All time” labels. Add a second assertion that removing the new period list fields still renders the existing all-time fixture through fallbacks.

- [ ] **Step 2: Run the test and verify RED**

Run: `npm --prefix frontend test -- src/__tests__/pageHeader.test.js`
Expected: FAIL because the view still reads all-time total/profile/top/recent/week fields.

- [ ] **Step 3: Implement the view changes**

In `StatsView.vue`:

- Extend the `period` fallback object with empty `unique`, top lists, `recent` and `weeks`.
- Add a `selectedPeriodLabel` computed from the selected `days` option.
- Use `period.total` for the four metric cells, source ledger and recent header.
- Use `period.unique` with `profile.unique` fallback for unique metrics.
- Use `period.top_tracks`, `period.top_artists`, `period.top_albums`, `period.recent` and `period.weeks`, each falling back to its existing all-time counterpart when absent.
- Replace “All time” labels/ARIA names on range-sensitive sections with `selectedPeriodLabel`; keep archive range and Last.fm import/backfill metadata global.
- Keep the Spotify-row filter and ten-row recent limit.

- [ ] **Step 4: Run frontend verification and confirm GREEN**

Run: `npm --prefix frontend test -- src/__tests__/pageHeader.test.js src/__tests__/statsPeriod.test.js src/__tests__/statsProfile.test.js src/__tests__/statsLocale.test.js`
Expected: PASS.

Run: `npm --prefix frontend test && npm --prefix frontend run build`
Expected: PASS; production build succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/views/StatsView.vue frontend/src/__tests__/pageHeader.test.js
git commit -m "feat(stats): apply selected period to all panels"
```

---

### Task 3: Update Stats documentation and API reference

**Files:**
- Modify: `README.md:139-143`
- Modify: `docs/features/stats.md`
- Modify: `docs/features/index.md:35`
- Modify: `docs/api-reference.md:2113-2255`
- Test: `docs/.vitepress/tests/statsDocs.test.mjs`

**Interfaces:**
- Consumes: Task 1's additive `playback.period` shape and Task 2's page behavior.
- Produces: user docs and API reference describe selected-period panels while retaining all-time compatibility fields.

- [ ] **Step 1: Update the documentation contract test**

In `docs/.vitepress/tests/statsDocs.test.mjs`, read `docs/features/stats.md` and assert it says the 7/30/90-day control applies to totals, source split, unique counts, top lists, recent plays and weekly buckets. Assert `docs/api-reference.md` documents the additive `period.unique`, `period.top_tracks`, `period.top_artists`, `period.top_albums`, `period.recent` and `period.weeks` fields and still describes top-level `total`/`profile` as all-time.

- [ ] **Step 2: Run the docs test and verify RED**

Run: `npm --prefix docs test -- statsDocs.test.mjs`
Expected: FAIL on the old “only selected-period summary” and four-week wording.

- [ ] **Step 3: Update the docs**

Rewrite the Stats period/profile/recent/top/listening-report sections to describe selected-period behavior. Update the feature index row, README Stats paragraph and API reference example/field descriptions. Document that `period.weeks` uses consecutive seven-day buckets anchored at the window start with a possible partial final bucket. Keep archive dates, imported-row count and backfill state explicitly global.

- [ ] **Step 4: Run docs verification and confirm GREEN**

Run: `npm --prefix docs test && npm --prefix docs run build`
Expected: PASS; dead links and anchors resolve.

- [ ] **Step 5: Commit**

```bash
git add README.md docs/features/stats.md docs/features/index.md docs/api-reference.md docs/.vitepress/tests/statsDocs.test.mjs
git commit -m "docs(stats): describe selected-period report"
```
