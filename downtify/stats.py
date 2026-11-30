"""Library + activity statistics for the Stats page.

Reads only existing stores: the activity log (downloads, playback),
likes, the playlist batch store, the library listing, and - when the
Spotify history import is on - the plays mirrored out of Spotify. No new
tables.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from . import stats_window
from .activity import RETENTION_DAYS
from .library_catalog import library_cover_maps

#: How many mirrored Spotify plays one response carries. The store keeps
#: a page of fifty; the page shows the newest handful of it.
SPOTIFY_RECENT_LIMIT = 10

#: How many of your own plays the response carries. The Stats page lists
#: them newest first and filters them by day when a heatmap cell is
#: clicked, so this has to be deeper than one evening of listening -
#: but not the whole retained year, which would dwarf every other field.
PLAYBACK_RECENT_LIMIT = 400

#: How many queues the "most played from" list names.
TOP_CONTEXTS_LIMIT = 10

#: How many weeks the listening heatmap spans. Tied to the activity
#: log's own retention, so the grid never promises days the log has
#: already pruned.
HEATMAP_WEEKS = max(1, RETENTION_DAYS // 7)


def _activity_kinds(
    log: Any, kind: str, user_id: int = 0
) -> list[dict[str, Any]]:
    """Every entry of one kind, via the log's own pagination."""

    out: list[dict[str, Any]] = []
    before = 0
    while True:
        page = log.entries(
            kinds=[kind], limit=100, before=before, user_id=user_id
        )
        out.extend(page['entries'])
        nxt = int(page.get('next') or 0)
        if not nxt or not page['entries']:
            break
        before = nxt
    return out


def _parse_at(value: str) -> str:
    # entries carry ISO strings; the first 10 chars are the date.
    return str(value or '')[:10]


def _text(value: Any) -> str:
    """A trimmed string, whatever the row actually held."""

    return str(value or '').strip()


def _played_days(activity: Any) -> Counter:
    """``{YYYY-MM-DD: plays}`` for one kind of activity entry."""

    return Counter(
        day for day in (_parse_at(e.get('at')) for e in activity or []) if day
    )


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _detail(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry's ``detail`` object, or ``{}`` if it isn't readable.

    The log writes JSON, but a row can still arrive empty or malformed
    (a restore from an older backup, a hand edit). Stats must show the
    play rather than fail the whole page over its detail.
    """

    raw = entry.get('detail')
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _play_source(entry: dict[str, Any]) -> tuple[str, str]:
    """``(queue title, queue kind)`` a play was served from.

    Players report where the queue came from - a playlist, an album, an
    artist, the library - so the Stats page can say *what you were
    playing* rather than only how much. Both are empty for a play the
    player didn't attribute (an old entry, or a bare library play).
    """

    track = _detail(entry).get('track')
    if not isinstance(track, dict):
        return '', ''
    return _text(track.get('context')), _text(track.get('context_type'))


def _track_fields(entry: dict[str, Any]) -> tuple[str, str, str]:
    track = _detail(entry).get('track')
    if not isinstance(track, dict):
        track = {}
    return (
        _text(track.get('artist')),
        _text(track.get('title')),
        _text(track.get('album')),
    )


def _recent_plays(
    entries: list[dict[str, Any]], limit: int = PLAYBACK_RECENT_LIMIT
) -> list[dict[str, Any]]:
    """Your newest plays, newest first, each with the queue it came from.

    *entries* arrives newest first (the log's own order), so the newest
    page of them is simply the head of the list.
    """

    out: list[dict[str, Any]] = []
    for entry in list(entries or [])[:limit]:
        at = str(entry.get('at') or '')
        context, kind = _play_source(entry)
        artist, title, album = _track_fields(entry)
        out.append({
            'at': at,
            'date': _parse_at(at),
            'summary': _text(entry.get('summary')),
            'artist': artist,
            'title': title,
            'album': album,
            'context': context,
            'context_type': kind,
            'source': 'downtify',
        })
    return out


def empty_listening_profile(*, today: Optional[date] = None) -> dict[str, Any]:
    end = today or _today()
    weeks = []
    for index in range(4):
        week_end = end - timedelta(days=(3 - index) * 7)
        weeks.append({
            'start': (week_end - timedelta(days=6)).isoformat(),
            'end': week_end.isoformat(),
            'count': 0,
        })
    return {
        'first_at': '',
        'last_at': '',
        'unique': {'tracks': 0, 'artists': 0, 'albums': 0},
        'by_source': {'downtify': 0, 'spotify': 0, 'lastfm': 0},
        'top_artists': [],
        'top_albums': [],
        'weeks': weeks,
    }


def _activity_listening_profile(
    entries: list[dict[str, Any]], *, today: Optional[date] = None
) -> dict[str, Any]:
    profile = empty_listening_profile(today=today)
    rows = list(entries or [])
    profile['first_at'] = min(
        (str(row.get('at') or '') for row in rows if row.get('at')),
        default='',
    )
    profile['last_at'] = max(
        (str(row.get('at') or '') for row in rows if row.get('at')),
        default='',
    )
    fields = [_track_fields(row) for row in rows]
    profile['unique'] = {
        'tracks': len({
            (artist.casefold(), title.casefold())
            for artist, title, _album in fields
            if artist or title
        }),
        'artists': len({
            artist for artist, _title, _album in fields if artist
        }),
        'albums': len({album for _artist, _title, album in fields if album}),
    }
    profile['by_source']['downtify'] = len(rows)
    profile['top_artists'] = [
        {'artist': artist, 'count': count}
        for artist, count in Counter(
            artist for artist, _title, _album in fields if artist
        ).most_common(10)
    ]
    album_counts = Counter(
        (album, artist) for artist, _title, album in fields if album
    )
    profile['top_albums'] = [
        {'album': album, 'artist': artist, 'count': count}
        for (album, artist), count in album_counts.most_common(8)
    ]
    daily = _played_days(rows)
    for week in profile['weeks']:
        start = date.fromisoformat(week['start'])
        week['count'] = sum(
            daily.get((start + timedelta(days=offset)).isoformat(), 0)
            for offset in range(7)
        )
    return profile


def _top_contexts(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The queues your plays came from, most played first."""

    counts = Counter(
        context
        for context, _kind in (_play_source(e) for e in entries or [])
        if context
    )
    return [
        {'context': context, 'count': count}
        for context, count in counts.most_common(TOP_CONTEXTS_LIMIT)
    ]


def _heatmap_from_counts(
    counts: Counter,
    weeks: int = HEATMAP_WEEKS,
    *,
    today: Optional[date] = None,
) -> list[dict[str, Any]]:
    span = max(1, min(int(weeks or 0), HEATMAP_WEEKS)) * 7
    end = today or _today()
    out: list[dict[str, Any]] = []
    day = end - timedelta(days=span - 1)
    for _ in range(span):
        stamp = day.isoformat()
        out.append({'date': stamp, 'count': counts.get(stamp, 0)})
        day += timedelta(days=1)
    return out


def build_activity_heatmap(
    activity: list[dict[str, Any]],
    weeks: int = HEATMAP_WEEKS,
    *,
    today: Optional[date] = None,
) -> list[dict[str, Any]]:
    """One ``{date, count}`` per day for the last *weeks* weeks."""

    return _heatmap_from_counts(_played_days(activity), weeks, today=today)


def _streak_from_counts(played: Counter, today: Optional[date] = None) -> int:
    cursor = today or _today()
    if cursor.isoformat() not in played:
        cursor -= timedelta(days=1)
    streak = 0
    while cursor.isoformat() in played:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def build_listening_streak(
    activity: list[dict[str, Any]], *, today: Optional[date] = None
) -> int:
    """Days in a row that had at least one play."""

    return _streak_from_counts(_played_days(activity), today=today)


def _spotify_recent(rows: Any) -> list[dict[str, Any]]:
    """The newest mirrored plays, trimmed to what the page shows.

    Rows arrive newest first from the history store; anything that is
    not a row is skipped rather than rendered as a blank line.
    """

    out: list[dict[str, Any]] = []
    for row in list(rows or [])[:SPOTIFY_RECENT_LIMIT]:
        if not isinstance(row, dict):
            continue
        out.append({
            'played_at': str(row.get('played_at') or ''),
            'artist_name': str(row.get('artist_name') or ''),
            'track_name': str(row.get('track_name') or ''),
            'album_name': str(row.get('album_name') or ''),
        })
    return out


def _spotify_play_count(value: Any, shown: int) -> int:
    """How many plays the history store holds in total."""

    try:
        count = int(value)
    except (TypeError, ValueError):
        count = 0
    # Never below what this same response lists.
    return max(0, count, shown)


def _cover_file(
    row: dict[str, Any],
    tracks: dict[tuple[str, str], str],
    albums: dict[tuple[str, str], str],
    album_titles: dict[str, str],
) -> str:
    """The library cover for one Stats row, by track then by album."""

    artist = str(row.get('artist') or '').strip().casefold()
    title = str(row.get('title') or '').strip().casefold()
    album = str(row.get('album') or '').strip().casefold()
    if title:
        found = tracks.get((artist, title))
        if found:
            return found
    if album:
        return albums.get((artist, album)) or album_titles.get(album) or ''
    return ''


def attach_cover_files(data: dict[str, Any], ctx: Any) -> None:
    """Give the Stats track and album rows their library cover file.

    The rows come from the listening history, which often has no album
    and names the artist the way the tags do; the library listing knows
    the cover file of every downloaded track. A missing library is not
    an error: the rows simply keep their letter tile.
    """

    try:
        tracks, albums, album_titles = library_cover_maps(ctx)
    except Exception:  # noqa: BLE001 - artwork is optional decoration
        return
    playback = data.get('playback') or {}
    period = playback.get('period') or {}
    profile = playback.get('profile') or {}
    groups = (
        playback.get('top_tracks'),
        playback.get('recent'),
        period.get('top_tracks'),
        period.get('recent'),
        period.get('top_albums'),
        profile.get('top_albums'),
    )
    for rows in groups:
        for row in rows or []:
            cover = _cover_file(row, tracks, albums, album_titles)
            if cover:
                row['cover_file'] = cover


def build_stats(
    *,
    activity: Any,
    track_count: int,
    likes: int = 0,
    playlist_count: int = 0,
    spotify_recent: Optional[list[dict[str, Any]]] = None,
    spotify_play_count: Optional[int] = None,
    user_id: int = 0,
    days: int = 30,
    playback: Any = None,
    listening_stats: Optional[dict[str, Any]] = None,
    day_stats: Optional[dict[str, Any]] = None,
    pattern_stats: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """The numbers the Stats page renders.

    *spotify_recent* is the page of plays mirrored out of Spotify,
    newest first (see ``downtify.spotify_history``); *spotify_play_count*
    is how many the store holds altogether. Without them the ``spotify``
    block is simply empty - the import is opt-in, so a server that never
    turned it on has nothing to report.

    The ``playback`` block carries the listening heatmap (one entry per
    day of the retained window), the current streak and the busiest day,
    all read from the same play entries as ``total`` and ``top_tracks``.
    It also carries ``recent`` - your newest plays, each with the queue
    it was served from - and ``top_contexts``, those plays grouped by
    queue, so the page can answer "what did I play, and from where".
    """

    window = stats_window.resolve_stats_days(days)
    downloads = (
        _activity_kinds(activity, 'download', user_id=user_id)
        if activity is not None
        else []
    )
    playbacks = (
        []
        if listening_stats is not None
        else _activity_kinds(activity, 'playback', user_id=user_id)
    )
    measured = (
        playback.summary(user_id, days=window)
        if playback is not None
        else {
            'seconds': 0,
            'plays': 0,
            'completions': 0,
            'skips': 0,
            'completion_rate': 0.0,
            'skip_rate': 0.0,
        }
    )

    now = datetime.now(timezone.utc)

    last_30 = 0
    for entry in downloads:
        try:
            at = datetime.fromisoformat(str(entry.get('at') or ''))
            days = (now - at).total_seconds() / 86400
            if days <= 30:
                last_30 += 1
        except (TypeError, ValueError):
            continue

    if listening_stats is None:
        counts = Counter(
            str(e.get('summary') or '') for e in playbacks if e.get('summary')
        )
        fields_by_summary = {
            str(entry.get('summary') or ''): _track_fields(entry)
            for entry in playbacks
            if entry.get('summary')
        }
        top_tracks = []
        for summary, count in counts.most_common(10):
            artist, title, album = fields_by_summary.get(summary, ('', '', ''))
            top_tracks.append({
                'summary': summary,
                'artist': artist,
                'title': title,
                'album': album,
                'count': count,
            })
        daily_counts = _played_days(playbacks)
        recent_plays = _recent_plays(playbacks)
        top_contexts = _top_contexts(playbacks)
        playback_total = len(playbacks)
        profile = _activity_listening_profile(playbacks)
    else:
        top_tracks = list(listening_stats.get('top_tracks') or [])
        daily_counts = Counter({
            str(row.get('date') or ''): int(row.get('count') or 0)
            for row in listening_stats.get('daily') or []
            if row.get('date')
        })
        recent_plays = list(listening_stats.get('recent') or [])
        top_contexts = list(listening_stats.get('top_contexts') or [])
        playback_total = int(listening_stats.get('total') or 0)
        profile = listening_stats.get('profile') or empty_listening_profile()
    per_day = Counter(_parse_at(e.get('at')) for e in downloads if e.get('at'))
    recent = _spotify_recent(spotify_recent)
    period = (
        listening_stats.get('period') if listening_stats is not None else None
    ) or {
        'days': window,
        'range': stats_window.stats_range_name(window),
        'total': playback_total,
        'by_source': profile.get(
            'by_source',
            {
                'downtify': 0,
                'spotify': 0,
                'lastfm': 0,
            },
        ),
    }
    unique = (
        listening_stats.get('unique') if listening_stats is not None else None
    ) or {'tracks': 0, 'artists': 0, 'albums': 0}
    track_time = (
        listening_stats.get('track_time')
        if listening_stats is not None
        else None
    ) or {
        'seconds': 0,
        'plays_with_duration': 0,
        'plays_without_duration': 0,
    }
    patterns = (
        listening_stats.get('patterns')
        if listening_stats is not None
        else None
    ) or {'by_hour': [0] * 24, 'by_weekday': [0] * 7}
    lastfm = (
        listening_stats.get('lastfm') if listening_stats is not None else None
    ) or {
        'loved_plays': 0,
        'mbid_plays': 0,
        'imported_plays': 0,
        'backfill': {'done': False, 'oldest_at': '', 'newest_at': ''},
    }

    heatmap = _heatmap_from_counts(daily_counts)
    busiest = max(
        (day for day in heatmap if day['count'] > 0),
        key=lambda day: day['count'],
        default=None,
    )

    return {
        'library': {
            'tracks': track_count,
            'playlists': playlist_count,
            'likes': likes,
        },
        'downloads': {
            'total': len(downloads),
            'last_30_days': last_30,
            'per_day': [
                {'date': day, 'count': count}
                for day, count in sorted(per_day.items())
            ][-30:],
        },
        'playback': {
            'total': playback_total,
            'measured': measured,
            'top_tracks': top_tracks,
            'heatmap': heatmap,
            'streak_days': _streak_from_counts(daily_counts),
            'best_day': (
                {'date': busiest['date'], 'count': busiest['count']}
                if busiest
                else {'date': '', 'count': 0}
            ),
            # What the plays were, and which queue served them: the page
            # lists these and filters them by the day a heatmap cell
            # stands for.
            'recent': recent_plays,
            'top_contexts': top_contexts,
            'profile': profile,
            'period': period,
            'unique': unique,
            'track_time': track_time,
            'patterns': patterns,
            'lastfm': lastfm,
            'day': day_stats or {'date': '', 'total': 0, 'plays': []},
            'pattern_detail': pattern_stats
            or {
                'kind': '',
                'bucket': None,
                'total': 0,
                'by_source': {'downtify': 0, 'spotify': 0, 'lastfm': 0},
                'top_tracks': [],
                'top_artists': [],
                'recent': [],
                'truncated': False,
            },
        },
        'spotify': {
            'recent': recent,
            'play_count': _spotify_play_count(spotify_play_count, len(recent)),
        },
    }
