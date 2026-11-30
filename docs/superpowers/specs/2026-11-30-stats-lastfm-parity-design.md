# Stats Last.fm Parity Design

## Intent

Make Downtify Stats match the user's Last.fm profile experience for core listening statistics: six real time ranges, complete range-scoped panels, an all-time general summary, and the remaining Last.fm report features planned in explicit phases. Keep Downtify's Technical Gazette identity and canonical Last.fm + Downtify source model.

## Goals

- Offer exactly **7 / 30 / 90 / 180 / 365 days / All time** through one global Stats selector.
- Default the Stats page to **All time**.
- Every range-sensitive panel follows the selection: total plays, source split, unique tracks/artists/albums, top track/artists/albums/tracks, recent plays, known track time, loved/MBID counts and the listening trend.
- All time means the complete stored canonical history, not 364 days.
- Preserve raw provider data and existing all-time API fields for Home and external clients.
- Add no day picker, social, player or commerce features.
- New Stats copy is English-only; the existing eight locales keep their current translations and fall back to English for new keys.

## Non-goals

- No Last.fm login or live Last.fm API calls from Stats GET.
- No Spotify as a Stats source; Spotify-only rows remain archive/reconciliation data.
- No hour-of-day, weekday-pattern or heatmap panels.
- No schema migration, new dependency, new endpoint or raw-data rewrite.
- No shoutbox, follows, neighbours, events, obsessions, leaderboards, recommendations, buy links, ads/Pro or playback controls.

## Current state and gaps

The merged `e0af404` change already scopes the main panels to 7/30/90 days and preserves all-time fields. It is not deployed; the live server remains on `b866575`.

Remaining gaps for parity:

1. The selector and API accept only 7/30/90; 180/365/all-time are rejected or silently become 30 days.
2. The 365-day window loses its oldest day because the daily query starts at today-363.
3. All-time has no true historical trend; `profile.weeks` is only four fixed weeks.
4. Track rankings group by rendered summary rather than normalized track identity; artist/album grouping is case-sensitive and ties get artificial distinct ranks.
5. There is no response/range match guard for stale or mismatched period payloads.
6. New range/report copy and tests assume three ranges and eight-locale parity.
7. Last.fm-style reports, pagination, cached non-library art and optional loved/tag/decade/fingerprint features are not planned in the current implementation.

## Approaches

### A. Phased core parity with additive API (chosen)

Ship six ranges, complete range scoping, true all-time summaries, bounded full-history trends, identity/rank fixes, accessibility and deployment first. Then add Last.fm listening reports/pagination/art and optional metadata-driven features in later phases. Existing API fields stay unchanged; new fields are additive.

### B. Full Last.fm clone in one release

Rejected: it would couple core range correctness to social/player/commerce features and metadata Downtify does not have. It would also delay fixing the live server.

### C. Range-only patch

Rejected: adding 180/365/all-time buttons without trend, identity, empty-state, accessibility and deployment work would repeat the current "code ready but server unchanged" failure.

## Architecture and behavior

### Shared window contract

Add a small shared resolver used by `/api/stats`, `build_stats`, `ListeningStore.stats`, `pattern_detail` and `PlaybackStore.summary`:

- `7, 30, 90, 180, 365` map to inclusive UTC calendar windows: today and the preceding `days - 1` days.
- `0` means All time.
- Unknown values keep the documented fallback to 30 for compatibility.
- `period.days` remains numeric; `period.range` is additive: `'days'` or `'all'`.

### Period aggregates

For every accepted range, the existing `period` block carries total, source split, unique counts, top tracks/artists/albums, recent plays and trend data. All time uses the whole canonical history with no date predicate. Top-level all-time fields remain untouched.

### Listening trend

Add additive `period.trend`:

```text
{ granularity: 'week' | 'month', buckets: [{ start, end, count }] }
```

- 7/30/90/180/365 days: consecutive seven-day buckets anchored at the selected window start; the final bucket may be partial.
- All time: calendar-month buckets from the first stored play month through the current month; the final month may be partial.
- Existing `period.weeks` and `profile.weeks` remain for compatibility; the new view prefers `period.trend`.
- This avoids both omitted history and hundreds of weekly DOM rows.

### Rankings and identity

- Top tracks group by normalized artist + title + album, matching Last.fm's album-aware track identity while retaining the existing summary/metadata row shape.
- Artists and albums group case-insensitively with deterministic count/name ordering.
- Equal counts share the same displayed rank; ordering remains deterministic.
- Empty names stay excluded where the aggregate requires them.

### Frontend

- One compact segmented control: `7 / 30 / 90 / 180 / 365 / All`; full English labels live in `title`/`aria-label`.
- Default selection is All time.
- `UiSegmented` gains roving keyboard focus and Arrow/Home/End handling.
- Every visible panel reads the matching `period.*` fields. A mismatched `period.days`/`period.range` shows a retryable range error instead of mislabeled data.
- Older payloads without `period` keep the existing all-time fallback.
- Remove the duplicate sidebar period-summary card; keep one selected-period source ledger.
- Rename the generic listening report to a range-aware listening trend.
- Range-specific empty copy distinguishes "no plays in this period" from "no listening history yet".

### Localization

- Add new keys only to `frontend/src/i18n/locales/en.js`.
- Existing translations in the other seven locales remain untouched.
- `t()` already falls back to English for missing keys; tests must prove that fallback instead of requiring duplicate translations.

## Phases

### Phase 1 — Core parity and live release (ship together)

1. Shared six-range/all-time window resolver and API support.
2. Correct 365-day boundary and true all-time period aggregates.
3. Weekly finite-range and monthly all-time trend.
4. Track/artist/album identity and shared-rank fixes.
5. Six-option accessible selector, All-time default, range-match guard and English-only new copy.
6. Duplicate summary cleanup, range-aware labels/empty/loading/error states.
7. Backend/frontend/docs tests, production builds and lint.
8. GitHub push, server deploy and live verification of all six ranges.

### Phase 2 — Last.fm listening reports and browsing

- Last.week / Last.month / Last.year report cards and calendar navigation.
- Growth versus prior period, average plays/day, longest streak and most active day.
- New artists/albums/tracks percentage and top-new items.
- Monthly/yearly comparison charts.
- Show-more/pagination for recent plays and top lists.
- Cached artist/track artwork where available; no network call inside Stats GET.
- Copy-link/share chart.

### Phase 3 — Optional metadata-driven Last.fm features

- Current loved-tracks page/sync if a supported Last.fm credential flow is added.
- Tags and tag matrices if a tag source is introduced.
- Music-by-decade if release-year metadata is available.
- Listening fingerprint using Downtify's own baseline: consistency, discovery, variety, concentration and replay rate.
- Artist/album/track detail pages with play history.

### Explicitly out of scope

Social/community features, commerce/subscriptions, playback/recommendations, global popularity/mainstream score, artist-country map and any feature requiring data Downtify does not store.

## Verification

- Backend fixtures prove all six ranges, the 365-day first day, all-time totals, monthly trend boundaries, Spotify exclusion and unchanged legacy fields.
- Frontend tests prove six options, All-time default, range mismatch handling, English fallback, shared ranks, empty periods and keyboard behavior.
- Docs describe the six values, all-time sentinel, trend semantics, global metadata and English-only new copy.
- Full pytest, frontend tests/build, docs tests/build, Ruff and configured Prettier checks pass before deployment.
- Live verification requests all six ranges and confirms the selected period/total/trend change on the server.
