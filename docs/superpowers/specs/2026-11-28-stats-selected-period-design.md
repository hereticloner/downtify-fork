# Stats selected-period design

## Intent

The 7/30/90-day selector must drive every range-sensitive Stats panel, not only the period summary. A user should be able to read the page as one consistent report for the selected UTC window.

## Goals

- Total plays, source split, unique tracks/artists/albums, top tracks/artists/albums, recent plays and weekly distribution use the selected 7/30/90-day window.
- Stats continues to count only canonical Last.fm + Downtify events.
- Existing all-time API fields remain unchanged for Home and other clients.
- Empty periods render the existing empty states without errors.

## Non-goals

- No schema, raw listening-data, retention or source-priority changes.
- No new date-range picker or custom ranges.
- Archive first/last dates and Last.fm import/backfill status remain global metadata.

## Constraints

- Preserve API compatibility and Technical Gazette styling.
- Keep eight locales and existing accessibility behavior.
- Reuse the current `playback.period` response block rather than introducing a second endpoint.

## Approaches

### A. Additive selected-period fields (chosen)

Extend `playback.period` with `unique`, `top_tracks`, `top_artists`, `top_albums`, `recent` and `weeks`. StatsView reads these fields, with fallback to the existing all-time fields for older servers. This keeps current API consumers working and makes the whole page consistent.

### B. Repurpose existing all-time fields (rejected)

Changing `playback.total`, `top_tracks`, `recent` and `profile` to period-scoped values would touch fewer frontend lines, but would silently change their meaning for Home and external API clients.

## Behavior

- The selected window remains UTC calendar days, inclusive of today.
- Weekly buckets are consecutive seven-day groups anchored at the selected window start; the final bucket may be partial.
- Period labels replace the current “All time” badges on range-sensitive sections.
- Global archive and import metadata keep their existing labels and values.
- Spotify-only rows remain excluded from every Stats aggregate.

## Verification

- Backend fixtures with events inside and outside 7/30/90-day windows prove period aggregates and unchanged all-time fields.
- Frontend tests prove StatsView renders period totals/top lists/recent/weeks and falls back safely for older responses.
- Ruff, frontend tests, docs tests/build and focused API tests remain green.
