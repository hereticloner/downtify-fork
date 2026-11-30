# Stats covers, resume artwork, mirror restart

## Intent

Make the Stats page feel like the Last.fm profile: every song and album shows
its artwork and opens the matching library page, the "Continue listening" card
shows the track's cover, and the Downtify Mirror Connect device stays
recoverable after a session drop.

## Non-goals

- No new endpoints, tables or dependencies.
- No Last.fm remote artwork; only artwork already in the local library.
- No new UI copy beyond reusing existing keys.

## Decisions

1. **Covers come from the library album index the page already loads.**
   `StatsView.vue` keeps `coverByAlbum`; a `rowCover(row)` helper returns the
   cover for a track row by album artist + album. Missing artwork keeps the
   existing `CoverArt` letter fallback.
2. **Recent plays swap the initials tile for the same cover.** The column
   heading reuses `stats.album` ("Album") because the tile is album art.
3. **Click targets:** album tiles and every track row link to the Album page
   (`{name:'Album', query:{artist, title: album}}`); a track without an album
   falls back to the Artist page. `RouterLink` keeps keyboard/AT behaviour.
4. **Resume card** uses `item.track.cover` when present, otherwise
   `coverURL(item.track.file)`; the stored playback record only carries `file`.
5. **Mirror restart bug:** a restarted mirror container keeps stale PulseAudio
   runtime paths, so `pactl` never answers and the entrypoint exits. Clear
   `/run/pulse`, `/tmp/pulse-*` and the stale `*-runtime` symlink before
   starting PulseAudio.
6. **Mirror session drop** (device missing from Spotify Connect while the
   process runs) is operational: restart the container. A daily 04:00 host
   restart keeps the session fresh.

## Risks

- Album covers only exist for downloaded albums; Last.fm-only rows keep letters.
- The daily mirror restart interrupts a mirrored play if one is running at
  04:00; it is silent, so only the Spotify record is cut.
