"""Canonical, cross-provider listening history for Stats."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from . import lastfm_history, spotify_history, stats_window
from .sqlite_utils import connect_sqlite

_SOURCE_PRIORITY = {'downtify': 0, 'lastfm': 1, 'spotify': 2}
_STATS_SOURCES = "('downtify', 'lastfm')"
_MAX_MATCH_SECONDS = 1800
DAY_PLAYS_LIMIT = 400


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def source_priority(source: str) -> int:
    return _SOURCE_PRIORITY[source]


def _clean(value: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def normalize_match_key(artist: str, title: str) -> str:
    return f'{_clean(artist)}|{_clean(title)}'


_TRACK_IDENTITY = (
    "stats_norm(artist) || '|' || stats_norm(title) || '|' || "
    'stats_norm(album)'
)
_ARTIST_IDENTITY = 'stats_norm(artist)'
_ALBUM_IDENTITY = "stats_norm(album) || '|' || stats_norm(artist)"
_SUMMARY_SQL = (
    "CASE WHEN artist != '' AND title != '' "
    "THEN artist || ' - ' || title "
    "WHEN title != '' THEN title ELSE artist END"
)


def _ranked_top_lists(
    conn: sqlite3.Connection, from_sql: str, args: Sequence[Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Canonical top lists: normalized identity, COUNT(*) and SQLite RANK()."""
    tracks_query = (
        f'WITH grouped AS (SELECT {_TRACK_IDENTITY} AS identity, '
        'MAX(artist) AS artist, MAX(title) AS title, MAX(album) AS album, '
        f'COUNT(*) AS count {from_sql} '
        "GROUP BY identity HAVING MAX(artist) != '' OR MAX(title) != ''), "
        'ranked AS (SELECT *, RANK() OVER (ORDER BY count DESC) AS rank '
        f'FROM grouped) SELECT {_SUMMARY_SQL} AS summary, artist, title, '
        'album, count, rank FROM ranked '
        'ORDER BY count DESC, summary, album, artist LIMIT 10'
    )
    artists_query = (
        f'WITH grouped AS (SELECT {_ARTIST_IDENTITY} AS identity, '
        'MAX(artist) AS artist, COUNT(*) AS count '
        f"{from_sql} AND artist != '' "
        'GROUP BY identity), '
        'ranked AS (SELECT *, RANK() OVER (ORDER BY count DESC) AS rank '
        'FROM grouped) SELECT artist, count, rank FROM ranked '
        'ORDER BY count DESC, artist LIMIT 10'
    )
    albums_query = (
        f'WITH grouped AS (SELECT {_ALBUM_IDENTITY} AS identity, '
        'MAX(album) AS album, MAX(artist) AS artist, COUNT(*) AS count '
        f"{from_sql} AND album != '' "
        'GROUP BY identity), '
        'ranked AS (SELECT *, RANK() OVER (ORDER BY count DESC) AS rank '
        'FROM grouped) SELECT album, artist, count, rank FROM ranked '
        'ORDER BY count DESC, album, artist LIMIT 8'
    )
    result = []
    for query in (tracks_query, artists_query, albums_query):
        rows: list[dict[str, Any]] = []
        for row in conn.execute(query, args).fetchall():
            item = dict(row)
            item['count'] = int(item['count'])
            item['rank'] = int(item['rank'])
            rows.append(item)
        result.append(rows)
    return result[0], result[1], result[2]


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _month_trend_buckets(
    counts: dict[str, int], today: date
) -> list[dict[str, Any]]:
    """Month buckets from the first play month through the current month."""
    if not counts:
        return []
    first = datetime.strptime(min(counts), '%Y-%m').date()
    current = today.replace(day=1)
    buckets: list[dict[str, Any]] = []
    while first <= current:
        next_month = date(
            first.year + (1 if first.month == 12 else 0),
            first.month % 12 + 1,
            1,
        )
        buckets.append({
            'start': first.isoformat(),
            'end': min(next_month - timedelta(days=1), today).isoformat(),
            'count': counts.get(first.strftime('%Y-%m'), 0),
        })
        first = next_month
    # shortcut: future-dated plays get no bucket, so they are absent from the
    # all-time trend; upgrade if future dates become legitimate input.
    return buckets


class ListeningStore:
    """One canonical play per real listen, with raw sources linked separately."""

    def __init__(self, db_path: Path) -> None:
        self._path = str(db_path)
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS listening_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    identity_key TEXT NOT NULL,
                    source_key TEXT NOT NULL,
                    played_at TEXT NOT NULL,
                    match_key TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    artist TEXT NOT NULL DEFAULT '',
                    album TEXT NOT NULL DEFAULT '',
                    spotify_track_id TEXT NOT NULL DEFAULT '',
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    context TEXT NOT NULL DEFAULT '',
                    context_type TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE (user_id, identity_key)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS listening_event_sources (
                    event_id INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    source_key TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (event_id, source)
                )
            """)
            columns = {
                row[1]
                for row in conn.execute(
                    'PRAGMA table_info(listening_event_sources)'
                )
            }
            if 'source_key' not in columns:
                conn.execute(
                    'ALTER TABLE listening_event_sources ADD COLUMN '
                    "source_key TEXT NOT NULL DEFAULT ''"
                )
            conn.execute(
                'CREATE INDEX IF NOT EXISTS listening_source_identity '
                'ON listening_event_sources (source, source_key)'
            )
            conn.execute(
                'CREATE INDEX IF NOT EXISTS listening_match '
                'ON listening_events (user_id, match_key, played_at)'
            )
            conn.execute(
                'CREATE INDEX IF NOT EXISTS listening_recent '
                'ON listening_events (user_id, played_at DESC)'
            )

    def _connect(self) -> sqlite3.Connection:
        conn = connect_sqlite(self._path, row_factory=True)
        conn.create_function('stats_norm', 1, _clean, deterministic=True)
        return conn

    def link_or_create(
        self,
        *,
        user_id: int,
        source: str,
        source_key: str,
        played_at: str,
        title: str,
        artist: str,
        album: str = '',
        spotify_track_id: str = '',
        duration_ms: int = 0,
        context: str = '',
        context_type: str = '',
    ) -> tuple[int, bool]:
        if source not in _SOURCE_PRIORITY:
            raise ValueError(f'unknown listening source: {source}')
        identity_key = f'{source}:{source_key}'
        match_key = normalize_match_key(artist, title)
        when = _parse_time(played_at)
        played_at = played_at if played_at.endswith('Z') else when.isoformat()
        duration = max(0, int(duration_ms or 0))
        with self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute(
                'SELECT s.event_id FROM listening_event_sources s '
                'JOIN listening_events e ON e.id=s.event_id '
                'WHERE e.user_id=? AND s.source=? AND s.source_key=?',
                (int(user_id), source, source_key),
            ).fetchone()
            if existing is None:
                existing = conn.execute(
                    'SELECT id FROM listening_events '
                    'WHERE user_id=? AND identity_key=?',
                    (int(user_id), identity_key),
                ).fetchone()
            if existing is not None:
                if 'event_id' in existing.keys():
                    event_id = int(existing['event_id'])
                else:
                    event_id = int(existing['id'])
                    conn.execute(
                        'UPDATE listening_event_sources SET source_key=? '
                        'WHERE event_id=? AND source=?',
                        (source_key, event_id, source),
                    )
                return event_id, False
            candidates = conn.execute(
                'SELECT * FROM listening_events '
                'WHERE user_id=? AND match_key=? '
                'AND julianday(played_at) BETWEEN julianday(?) - ? '
                'AND julianday(?) + ? '
                'ORDER BY ABS(julianday(played_at) - julianday(?))',
                (
                    int(user_id),
                    match_key,
                    played_at,
                    _MAX_MATCH_SECONDS / 86400,
                    played_at,
                    _MAX_MATCH_SECONDS / 86400,
                    played_at,
                ),
            ).fetchall()
            for candidate in candidates:
                linked = conn.execute(
                    'SELECT 1 FROM listening_event_sources '
                    'WHERE event_id=? AND source=?',
                    (candidate['id'], source),
                ).fetchone()
                if linked is not None:
                    continue
                delta = abs(
                    (
                        _parse_time(candidate['played_at']) - when
                    ).total_seconds()
                )
                window = max(
                    300,
                    min(
                        max(duration, int(candidate['duration_ms'])) / 1000
                        + 300,
                        _MAX_MATCH_SECONDS,
                    ),
                )
                if delta > window:
                    continue
                if source_priority(source) < source_priority(
                    candidate['source']
                ):
                    conn.execute(
                        'UPDATE listening_events SET source=?, source_key=?, '
                        'played_at=?, match_key=?, title=?, artist=?, album=?, '
                        'spotify_track_id=?, duration_ms=?, context=?, '
                        'context_type=? WHERE id=?',
                        (
                            source,
                            source_key,
                            played_at,
                            match_key,
                            title,
                            artist,
                            album,
                            spotify_track_id,
                            duration,
                            context,
                            context_type,
                            candidate['id'],
                        ),
                    )
                conn.execute(
                    'INSERT INTO listening_event_sources '
                    '(event_id, source, source_key) VALUES (?, ?, ?)',
                    (candidate['id'], source, source_key),
                )
                return int(candidate['id']), False
            cursor = conn.execute(
                'INSERT INTO listening_events '
                '(user_id, source, identity_key, source_key, played_at, '
                'match_key, title, artist, album, spotify_track_id, '
                'duration_ms, context, context_type, created_at) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    int(user_id),
                    source,
                    identity_key,
                    source_key,
                    played_at,
                    match_key,
                    title,
                    artist,
                    album,
                    spotify_track_id,
                    duration,
                    context,
                    context_type,
                    _now(),
                ),
            )
            event_id = int(cursor.lastrowid)
            conn.execute(
                'INSERT INTO listening_event_sources '
                '(event_id, source, source_key) VALUES (?, ?, ?)',
                (event_id, source, source_key),
            )
        return event_id, True

    def reconcile_lastfm_sources(self) -> int:
        """Re-point legacy Spotify winners to their linked Last.fm rows."""

        with self._connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if lastfm_history.TABLE not in tables:
                return 0
            rows = conn.execute(
                'SELECT e.id, e.source, e.source_key, e.played_at, e.title, '
                'e.artist, e.album, e.duration_ms, e.context, e.context_type, '
                'l.source_key AS lastfm_key, l.played_at AS lastfm_at, '
                'l.track_name, l.artist_name, l.album_name '
                'FROM listening_events e '
                'JOIN listening_event_sources s '
                "ON s.event_id=e.id AND s.source='lastfm' "
                f'JOIN {lastfm_history.TABLE} l ON '
                '(l.source_key=s.source_key OR '
                "(s.source_key='' AND l.listening_event_id=e.id)) "
                'WHERE NOT EXISTS ('
                'SELECT 1 FROM listening_event_sources d '
                "WHERE d.event_id=e.id AND d.source='downtify') "
                'ORDER BY e.id, l.id'
            ).fetchall()
            changed = 0
            seen: set[int] = set()
            for row in rows:
                event_id = int(row['id'])
                if event_id in seen:
                    continue
                seen.add(event_id)
                values = (
                    str(row['lastfm_key']),
                    str(row['lastfm_at']),
                    str(row['track_name']),
                    str(row['artist_name']),
                    str(row['album_name']),
                )
                if (
                    row['source'] == 'lastfm'
                    and row['source_key'] == values[0]
                    and row['played_at'] == values[1]
                    and row['title'] == values[2]
                    and row['artist'] == values[3]
                    and row['album'] == values[4]
                    and int(row['duration_ms']) == 0
                    and not row['context']
                    and not row['context_type']
                ):
                    continue
                cursor = conn.execute(
                    'UPDATE listening_events SET source=?, source_key=?, '
                    'played_at=?, title=?, artist=?, album=?, duration_ms=0, '
                    "context='', context_type='' WHERE id=?",
                    ('lastfm', *values, event_id),
                )
                changed += max(0, int(cursor.rowcount))
            return changed

    def backfill_activity(self, activity: Any) -> int:
        created = 0
        before = 0
        while True:
            page = activity.entries(
                kinds=['playback'], limit=100, before=before, user_id=0
            )
            for entry in page['entries']:
                detail = entry.get('detail')
                track = (
                    detail.get('track') if isinstance(detail, dict) else None
                )
                if not isinstance(track, dict):
                    track = {}
                try:
                    duration_ms = int(float(track.get('duration') or 0) * 1000)
                except (TypeError, ValueError):
                    duration_ms = 0
                summary = str(entry.get('summary') or '').strip()
                _event_id, landed = self.link_or_create(
                    user_id=int(entry.get('user_id') or 0),
                    source='downtify',
                    source_key=f'activity:{entry["id"]}',
                    played_at=str(entry.get('at') or ''),
                    title=str(track.get('title') or summary).strip(),
                    artist=str(track.get('artist') or '').strip(),
                    album=str(track.get('album') or '').strip(),
                    spotify_track_id=str(track.get('track_id') or '').strip(),
                    duration_ms=duration_ms,
                    context=str(track.get('context') or '').strip(),
                    context_type=str(track.get('context_type') or '').strip(),
                )
                created += int(landed)
            nxt = int(page.get('next') or 0)
            if not nxt or not page['entries']:
                break
            before = nxt
        return created

    def stats(
        self, user_id: int = 0, recent_limit: int = 400, *, days: int = 30
    ) -> dict[str, Any]:
        where = (
            f'WHERE user_id=? AND source IN {_STATS_SOURCES}'
            if user_id
            else f'WHERE source IN {_STATS_SOURCES}'
        )
        args: list[Any] = [int(user_id)] if user_id else []
        summary_sql = (
            "CASE WHEN artist != '' AND title != '' "
            "THEN artist || ' - ' || title "
            "WHEN title != '' THEN title ELSE artist END"
        )
        cutoff = (
            datetime.now(timezone.utc).date() - timedelta(days=363)
        ).isoformat()
        window = stats_window.resolve_stats_days(days)
        today = datetime.now(timezone.utc).date()
        window_start, window_end = stats_window.stats_window_bounds(
            window, today
        )
        if window_start is None:
            period_where = where
            period_range_sql = ''
            period_args: tuple[Any, ...] = tuple(args)
        else:
            period_where = f'{where} AND '
            period_range_sql = 'date(played_at) BETWEEN ? AND ?'
            period_args = (
                *args,
                window_start.isoformat(),
                window_end.isoformat(),
            )
        period_from = f'FROM listening_events {period_where}{period_range_sql}'
        loved_plays = 0
        mbid_plays = 0
        imported_plays = 0
        with self._connect() as conn:
            total = int(
                conn.execute(
                    f'SELECT COUNT(*) FROM listening_events {where}', args
                ).fetchone()[0]
            )
            top_tracks, top_artists, top_albums = _ranked_top_lists(
                conn, f'FROM listening_events {where}', args
            )
            profile_unique = conn.execute(
                'SELECT '
                "COUNT(DISTINCT CASE WHEN match_key != '|' THEN match_key END) "
                "AS tracks, COUNT(DISTINCT NULLIF(artist, '')) AS artists, "
                "COUNT(DISTINCT NULLIF(album, '')) AS albums "
                f'FROM listening_events {where}',
                args,
            ).fetchone()
            profile_sources = {source: 0 for source in _SOURCE_PRIORITY}
            for row in conn.execute(
                'SELECT source, COUNT(*) AS count '
                f'FROM listening_events {where} GROUP BY source',
                args,
            ):
                if row['source'] in profile_sources:
                    profile_sources[row['source']] = int(row['count'])
            profile_range = conn.execute(
                'SELECT MIN(played_at) AS first_at, MAX(played_at) AS last_at '
                f'FROM listening_events {where}',
                args,
            ).fetchone()
            daily_where = f'{where} AND '
            daily = [
                {'date': row['day'], 'count': int(row['count'])}
                for row in conn.execute(
                    'SELECT date(played_at) AS day, COUNT(*) AS count '
                    f'FROM listening_events {daily_where}'
                    'date(played_at)>=? GROUP BY day ORDER BY day',
                    (*args, cutoff),
                ).fetchall()
            ]
            # Period weeks need their own daily counts: the retained
            # heatmap window starts a day later than a 365-day period.
            period_daily_counts: dict[str, int] = {}
            if window_start is not None:
                period_daily_counts = {
                    row['day']: int(row['count'])
                    for row in conn.execute(
                        'SELECT date(played_at) AS day, COUNT(*) AS count '
                        f'{period_from} GROUP BY day',
                        period_args,
                    ).fetchall()
                }
            month_counts: dict[str, int] = {}
            if window_start is None:
                month_counts = {
                    row['month']: int(row['count'])
                    for row in conn.execute(
                        "SELECT strftime('%Y-%m', played_at) AS month, "
                        'COUNT(*) AS count '
                        f'FROM listening_events {where} GROUP BY month',
                        args,
                    ).fetchall()
                }
            recent = [
                {
                    'at': row['played_at'],
                    'date': row['day'],
                    'summary': row['summary'],
                    'artist': row['artist'],
                    'title': row['title'],
                    'album': row['album'],
                    'context': row['context'],
                    'context_type': row['context_type'],
                    'source': row['source'],
                }
                for row in conn.execute(
                    f'SELECT played_at, date(played_at) AS day, '
                    f'{summary_sql} AS summary, artist, title, album, context, '
                    f'context_type, source FROM listening_events {where} '
                    'ORDER BY played_at DESC, id DESC LIMIT ?',
                    (*args, max(1, int(recent_limit))),
                ).fetchall()
            ]
            contexts = [
                {'context': row['context'], 'count': int(row['count'])}
                for row in conn.execute(
                    'SELECT context, COUNT(*) AS count '
                    f'FROM listening_events {where}'
                    + " AND context != ''"
                    + ' GROUP BY context ORDER BY count DESC, context LIMIT 10',
                    args,
                ).fetchall()
            ]
            by_source = {source: 0 for source in _SOURCE_PRIORITY}
            for row in conn.execute(
                'SELECT source, COUNT(*) AS count '
                f'{period_from} GROUP BY source',
                period_args,
            ):
                if row['source'] in by_source:
                    by_source[row['source']] = int(row['count'])
            unique = conn.execute(
                'SELECT '
                "COUNT(DISTINCT CASE WHEN match_key != '|' THEN match_key END) "
                "AS tracks, COUNT(DISTINCT NULLIF(artist, '')) AS artists, "
                "COUNT(DISTINCT NULLIF(album, '')) AS albums "
                f'{period_from}',
                period_args,
            ).fetchone()
            period_top_tracks, period_top_artists, period_top_albums = (
                _ranked_top_lists(conn, period_from, period_args)
            )
            period_recent = [
                {
                    'at': row['played_at'],
                    'date': row['day'],
                    'summary': row['summary'],
                    'artist': row['artist'],
                    'title': row['title'],
                    'album': row['album'],
                    'context': row['context'],
                    'context_type': row['context_type'],
                    'source': row['source'],
                }
                for row in conn.execute(
                    f'SELECT played_at, date(played_at) AS day, '
                    f'{summary_sql} AS summary, artist, title, album, context, '
                    f'context_type, source {period_from} '
                    'ORDER BY played_at DESC, id DESC LIMIT ?',
                    (*period_args, max(1, int(recent_limit))),
                ).fetchall()
            ]
            duration = conn.execute(
                'SELECT COALESCE(SUM(CASE WHEN duration_ms > 0 '
                'THEN duration_ms ELSE 0 END), 0) AS duration_ms, '
                'COALESCE(SUM(CASE WHEN duration_ms > 0 THEN 1 ELSE 0 END), 0) '
                f'AS with_duration {period_from}',
                period_args,
            ).fetchone()
            by_hour = [0] * 24
            by_weekday = [0] * 7
            for row in conn.execute(
                "SELECT CAST(strftime('%H', played_at) AS INTEGER) AS hour, "
                f'COUNT(*) AS count {period_from} GROUP BY hour',
                period_args,
            ):
                if row['hour'] is not None and 0 <= int(row['hour']) < 24:
                    by_hour[int(row['hour'])] = int(row['count'])
            for row in conn.execute(
                "SELECT CAST(strftime('%w', played_at) AS INTEGER) AS weekday, "
                f'COUNT(*) AS count {period_from} GROUP BY weekday',
                period_args,
            ):
                if row['weekday'] is not None and 0 <= int(row['weekday']) < 7:
                    by_weekday[int(row['weekday'])] = int(row['count'])
            has_lastfm = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (lastfm_history.TABLE,),
            ).fetchone()
            if has_lastfm:
                event_where = (
                    f'WHERE e.user_id=? AND e.source IN {_STATS_SOURCES}'
                    if user_id
                    else f'WHERE e.source IN {_STATS_SOURCES}'
                )
                loved_sql = (
                    'CASE WHEN json_valid(l.raw_json) THEN '
                    "CAST(json_extract(l.raw_json, '$.loved') AS INTEGER) "
                    'ELSE 0 END'
                )
                event_range_sql = (
                    'AND date(e.played_at) BETWEEN ? AND ?'
                    if window_start is not None
                    else ''
                )
                detail = conn.execute(
                    'SELECT COUNT(DISTINCT CASE WHEN '
                    f'{loved_sql} = 1 THEN e.id END) AS loved, '
                    "COUNT(DISTINCT CASE WHEN l.mbid != '' THEN e.id END) AS mbid "
                    f'FROM listening_events e JOIN {lastfm_history.TABLE} l '
                    'ON l.listening_event_id=e.id '
                    f'{event_where} {event_range_sql}',
                    period_args,
                ).fetchone()
                loved_plays = int(detail['loved'])
                mbid_plays = int(detail['mbid'])
                imported_plays = int(
                    conn.execute(
                        f'SELECT COUNT(*) FROM {lastfm_history.TABLE}'
                    ).fetchone()[0]
                )
        period_total = sum(by_source.values())
        with_duration = int(duration['with_duration'])
        daily_counts = {row['date']: row['count'] for row in daily}
        weeks = []
        for index in range(4):
            end = today - timedelta(days=(3 - index) * 7)
            start = end - timedelta(days=6)
            weeks.append({
                'start': start.isoformat(),
                'end': end.isoformat(),
                'count': sum(
                    daily_counts.get(
                        (start + timedelta(days=offset)).isoformat(), 0
                    )
                    for offset in range(7)
                ),
            })
        period_weeks = []
        if window_start is not None:
            start = window_start
            end_limit = window_end
            while start <= end_limit:
                end = min(start + timedelta(days=6), end_limit)
                period_weeks.append({
                    'start': start.isoformat(),
                    'end': end.isoformat(),
                    'count': sum(
                        period_daily_counts.get(
                            (start + timedelta(days=offset)).isoformat(), 0
                        )
                        for offset in range((end - start).days + 1)
                    ),
                })
                start = end + timedelta(days=1)
        # Finite windows reuse the period-scoped weeks; all time needs months.
        if window_start is None:
            trend = {
                'granularity': 'month',
                'buckets': _month_trend_buckets(month_counts, today),
            }
        else:
            trend = {'granularity': 'week', 'buckets': period_weeks}
        period_unique = {
            'tracks': int(unique['tracks']),
            'artists': int(unique['artists']),
            'albums': int(unique['albums']),
        }
        state = lastfm_history.import_state(self._path)
        lastfm = {
            'loved_plays': loved_plays,
            'mbid_plays': mbid_plays,
            'imported_plays': imported_plays,
            'backfill': {
                'done': bool(state['backfill_done']),
                'oldest_at': state['oldest_at'],
                'newest_at': state['newest_at'],
            },
        }
        return {
            'total': total,
            'top_tracks': top_tracks,
            'daily': daily,
            'recent': recent,
            'top_contexts': contexts,
            'profile': {
                'first_at': profile_range['first_at'] or '',
                'last_at': profile_range['last_at'] or '',
                'unique': {
                    'tracks': int(profile_unique['tracks']),
                    'artists': int(profile_unique['artists']),
                    'albums': int(profile_unique['albums']),
                },
                'by_source': profile_sources,
                'top_artists': top_artists,
                'top_albums': top_albums,
                'weeks': weeks,
            },
            'period': {
                'days': window,
                'range': stats_window.stats_range_name(window),
                'total': period_total,
                'by_source': by_source,
                'unique': period_unique,
                'top_tracks': period_top_tracks,
                'top_artists': period_top_artists,
                'top_albums': period_top_albums,
                'recent': period_recent,
                'weeks': period_weeks,
                'trend': trend,
            },
            'unique': dict(period_unique),
            'track_time': {
                'seconds': int(duration['duration_ms']) // 1000,
                'plays_with_duration': with_duration,
                'plays_without_duration': period_total - with_duration,
            },
            'patterns': {'by_hour': by_hour, 'by_weekday': by_weekday},
            'lastfm': lastfm,
        }

    def pattern_detail(
        self,
        user_id: int,
        days: int,
        kind: str,
        bucket: int,
        *,
        top_limit: int = 5,
        recent_limit: int = 50,
    ) -> dict[str, Any]:
        """Exact canonical plays for one UTC hour or weekday bucket."""

        if kind not in {'hour', 'weekday'}:
            raise ValueError('kind must be hour or weekday')
        try:
            selected = int(bucket)
        except (TypeError, ValueError) as exc:
            raise ValueError('bucket must be an integer') from exc
        maximum = 23 if kind == 'hour' else 6
        if selected < 0 or selected > maximum:
            raise ValueError('bucket is out of range')
        window = stats_window.resolve_stats_days(days)
        today = datetime.now(timezone.utc).date()
        window_start, window_end = stats_window.stats_window_bounds(
            window, today
        )
        where = (
            f'WHERE user_id=? AND source IN {_STATS_SOURCES}'
            if user_id
            else f'WHERE source IN {_STATS_SOURCES}'
        )
        args: list[Any] = [int(user_id)] if user_id else []
        period_where = f'{where} AND '
        bucket_sql = (
            "CAST(strftime('%H', played_at) AS INTEGER)"
            if kind == 'hour'
            else "CAST(strftime('%w', played_at) AS INTEGER)"
        )
        if window_start is None:
            period_range_sql = ''
            bucket_args: tuple[Any, ...] = (*args, selected)
        else:
            period_range_sql = 'date(played_at) BETWEEN ? AND ? AND '
            bucket_args = (
                *args,
                window_start.isoformat(),
                window_end.isoformat(),
                selected,
            )
        bucket_where = f'{period_where}{period_range_sql}{bucket_sql}=?'
        summary_sql = (
            "CASE WHEN artist != '' AND title != '' "
            "THEN artist || ' - ' || title "
            "WHEN title != '' THEN title ELSE artist END"
        )
        with self._connect() as conn:
            total = int(
                conn.execute(
                    f'SELECT COUNT(*) FROM listening_events {bucket_where}',
                    bucket_args,
                ).fetchone()[0]
            )
            by_source = {source: 0 for source in _SOURCE_PRIORITY}
            for row in conn.execute(
                'SELECT source, COUNT(*) AS count FROM listening_events '
                f'{bucket_where} GROUP BY source',
                bucket_args,
            ):
                if row['source'] in by_source:
                    by_source[row['source']] = int(row['count'])
            limit = max(1, min(int(top_limit), 20))
            tracks_query = (
                f'WITH grouped AS (SELECT {_TRACK_IDENTITY} AS identity, '
                'MAX(artist) AS artist, MAX(title) AS title, '
                'MAX(album) AS album, COUNT(*) AS count '
                f'FROM listening_events {bucket_where} '
                "GROUP BY identity HAVING MAX(artist) != '' "
                "OR MAX(title) != ''), "
                'ranked AS (SELECT *, RANK() OVER (ORDER BY count DESC) '
                f'AS rank FROM grouped) SELECT {_SUMMARY_SQL} AS summary, '
                'artist, title, album, count, rank FROM ranked '
                'ORDER BY count DESC, summary, album, artist LIMIT ?'
            )
            artists_query = (
                f'WITH grouped AS (SELECT {_ARTIST_IDENTITY} AS identity, '
                'MAX(artist) AS artist, COUNT(*) AS count '
                f"FROM listening_events {bucket_where} AND artist != '' "
                'GROUP BY identity), '
                'ranked AS (SELECT *, RANK() OVER (ORDER BY count DESC) '
                'AS rank FROM grouped) SELECT artist, count, rank '
                'FROM ranked ORDER BY count DESC, artist LIMIT ?'
            )
            top_tracks = []
            for row in conn.execute(
                tracks_query, (*bucket_args, limit)
            ).fetchall():
                top_tracks.append({
                    'summary': row['summary'],
                    'artist': row['artist'],
                    'title': row['title'],
                    'album': row['album'],
                    'count': int(row['count']),
                    'rank': int(row['rank']),
                })
            top_artists = []
            for row in conn.execute(
                artists_query, (*bucket_args, limit)
            ).fetchall():
                top_artists.append({
                    'artist': row['artist'],
                    'count': int(row['count']),
                    'rank': int(row['rank']),
                })
            recent = [
                {
                    'at': row['played_at'],
                    'date': row['day'],
                    'summary': row['summary'],
                    'context': row['context'],
                    'context_type': row['context_type'],
                    'source': row['source'],
                }
                for row in conn.execute(
                    f'SELECT played_at, date(played_at) AS day, '
                    f'{summary_sql} AS summary, context, context_type, source '
                    f'FROM listening_events {bucket_where} '
                    'ORDER BY played_at DESC, id DESC LIMIT ?',
                    (*bucket_args, max(1, min(int(recent_limit), 200))),
                ).fetchall()
            ]
        return {
            'kind': kind,
            'bucket': selected,
            'total': total,
            'by_source': by_source,
            'top_tracks': top_tracks,
            'top_artists': top_artists,
            'recent': recent,
            'truncated': total > len(recent),
        }

    def day_plays(
        self,
        on_date: str,
        user_id: int = 0,
        limit: int = DAY_PLAYS_LIMIT,
    ) -> dict[str, Any]:
        """One exact UTC day, with its true total and a bounded play page."""

        empty = {'date': str(on_date or ''), 'total': 0, 'plays': []}
        if not on_date:
            return empty
        where = (
            f'WHERE user_id=? AND source IN {_STATS_SOURCES}'
            if user_id
            else f'WHERE source IN {_STATS_SOURCES}'
        )
        args: list[Any] = [int(user_id)] if user_id else []
        summary_sql = (
            "CASE WHEN artist != '' AND title != '' "
            "THEN artist || ' - ' || title "
            "WHEN title != '' THEN title ELSE artist END"
        )
        with self._connect() as conn:
            day_where = f'{where} AND '
            day_args: tuple[Any, ...] = (*args, str(on_date))
            total = int(
                conn.execute(
                    'SELECT COUNT(*) FROM listening_events '
                    f'{day_where}date(played_at)=?',
                    day_args,
                ).fetchone()[0]
            )
            plays = [
                {
                    'at': row['played_at'],
                    'date': row['day'],
                    'summary': row['summary'],
                    'context': row['context'],
                    'context_type': row['context_type'],
                    'source': row['source'],
                }
                for row in conn.execute(
                    f'SELECT played_at, date(played_at) AS day, {summary_sql} AS summary, context, '
                    f'context_type, source FROM listening_events {day_where}'
                    'date(played_at)=? '
                    'ORDER BY played_at DESC, id DESC LIMIT ?',
                    (*day_args, max(1, min(int(limit), DAY_PLAYS_LIMIT))),
                ).fetchall()
            ]
        return {'date': str(on_date), 'total': total, 'plays': plays}

    @staticmethod
    def _fill_spotify_event(conn: sqlite3.Connection, row: Any) -> int:
        try:
            context = json.loads(row['context_json'] or '{}')
        except (TypeError, ValueError):
            context = {}
        if not isinstance(context, dict):
            context = {}
        event_id = int(row['listening_event_id'])
        event = conn.execute(
            'SELECT album, context, context_type FROM listening_events WHERE id=?',
            (event_id,),
        ).fetchone()
        if event is None:
            return 0
        raw_values = {
            'album': str(row['album_name'] or '').strip(),
            'context': str(
                context.get('uri') or context.get('href') or ''
            ).strip(),
            'context_type': str(context.get('type') or '').strip(),
        }
        assignments: list[str] = []
        conditions: list[str] = []
        values: list[Any] = []
        for column, value in raw_values.items():
            if value and not str(event[column] or '').strip():
                assignments.append(f'{column}=?')
                conditions.append(f"{column}=''")
                values.append(value)
        if not assignments:
            return 0
        cursor = conn.execute(
            'UPDATE listening_events SET '
            + ', '.join(assignments)
            + " WHERE id=? AND source!='lastfm' AND "
            + ' AND '.join(conditions),
            (*values, event_id),
        )
        return max(0, int(cursor.rowcount))

    def _enrich_spotify_rows(self, conn: sqlite3.Connection, size: int) -> int:
        updated = 0
        last_id = 0
        while True:
            rows = conn.execute(
                f'SELECT id, listening_event_id, album_name, context_json '
                f'FROM {spotify_history.TABLE} '
                'WHERE id>? AND listening_event_id IS NOT NULL '
                "AND (album_name != '' OR context_json NOT IN ('', '{}')) "
                'ORDER BY id LIMIT ?',
                (last_id, size),
            ).fetchall()
            if not rows:
                return updated
            for row in rows:
                updated += self._fill_spotify_event(conn, row)
            last_id = int(rows[-1]['id'])

    @staticmethod
    def _enrich_lastfm_rows(conn: sqlite3.Connection, size: int) -> int:
        updated = 0
        last_id = 0
        while True:
            rows = conn.execute(
                f'SELECT id, listening_event_id, album_name '
                f'FROM {lastfm_history.TABLE} WHERE id>? '
                'AND listening_event_id IS NOT NULL '
                "AND album_name != '' ORDER BY id LIMIT ?",
                (last_id, size),
            ).fetchall()
            if not rows:
                return updated
            for row in rows:
                cursor = conn.execute(
                    'UPDATE listening_events SET album=? '
                    "WHERE id=? AND album=''",
                    (
                        str(row['album_name'] or '').strip(),
                        int(row['listening_event_id']),
                    ),
                )
                updated += max(0, int(cursor.rowcount))
            last_id = int(rows[-1]['id'])

    def enrich_from_raw(self, batch_size: int = 500) -> int:
        """Fill blank canonical metadata from linked raw provider rows."""

        size = max(1, min(int(batch_size), 5000))
        try:
            with self._connect() as conn:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
                if spotify_history.TABLE in tables:
                    return self._enrich_spotify_rows(conn, size) + (
                        self._enrich_lastfm_rows(conn, size)
                        if lastfm_history.TABLE in tables
                        else 0
                    )
                if lastfm_history.TABLE in tables:
                    return self._enrich_lastfm_rows(conn, size)
        except sqlite3.Error:
            return 0
        return 0

    def forget_user(self, user_id: int) -> int:
        with self._connect() as conn:
            before = conn.total_changes
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            for table in ('spotify_recently_played', 'lastfm_recent_tracks'):
                if table in tables:
                    conn.execute(
                        f'DELETE FROM {table} WHERE user_id=?', (int(user_id),)
                    )
            conn.execute(
                'DELETE FROM listening_event_sources WHERE event_id IN '
                '(SELECT id FROM listening_events WHERE user_id=?)',
                (int(user_id),),
            )
            conn.execute(
                'DELETE FROM listening_events WHERE user_id=?', (int(user_id),)
            )
            return conn.total_changes - before


async def bootstrap_listening_history(
    activity: Any,
    db_path: Any,
    listening: Any,
    *,
    user_id: int,
    batch_size: int = 200,
    pause: float = 0.05,
) -> int:
    """Drain provider backlogs without holding up application startup."""

    linked = 0
    for module in (spotify_history, lastfm_history):
        while True:
            count = await asyncio.to_thread(
                module.link_pending,
                db_path,
                listening,
                user_id=user_id,
                limit=batch_size,
            )
            linked += count
            if not count:
                break
            await asyncio.sleep(pause)
    await asyncio.to_thread(listening.backfill_activity, activity)
    await asyncio.to_thread(listening.enrich_from_raw)
    await asyncio.to_thread(listening.reconcile_lastfm_sources)
    return linked


async def catch_up_listening_history(
    settings: Any,
    db_path: Any,
    listening: Any,
    *,
    user_id: int,
    persist_tokens: Optional[Callable[[dict[str, Any]], Any]] = None,
) -> dict[str, Any]:
    """One bounded provider sweep at startup; a failure stays in its summary.

    Both providers are asked for their newest page concurrently. Tokens are
    handed to *persist_tokens* and stripped before the summary is returned
    or logged, so no credential can escape into a log line.
    """

    def as_summary(result: Any) -> dict[str, Any]:
        if isinstance(result, dict):
            return dict(result)
        return {'error': type(result).__name__}

    spotify_job = asyncio.to_thread(
        spotify_history.run_once,
        settings,
        db_path,
        user_id=user_id,
        listening=listening,
    )
    lastfm_job = asyncio.to_thread(
        lastfm_history.run_once,
        settings,
        db_path,
        user_id=user_id,
        listening=listening,
        max_pages=1,
    )
    spotify, lastfm = await asyncio.gather(
        spotify_job, lastfm_job, return_exceptions=True
    )
    spotify_summary = as_summary(spotify)
    lastfm_summary = as_summary(lastfm)
    tokens = spotify_summary.pop('tokens', None)
    if persist_tokens is not None and tokens:
        await asyncio.to_thread(persist_tokens, tokens)
    reconciled = await asyncio.to_thread(listening.reconcile_lastfm_sources)
    return {
        'spotify': spotify_summary,
        'lastfm': lastfm_summary,
        'reconciled': reconciled,
    }
