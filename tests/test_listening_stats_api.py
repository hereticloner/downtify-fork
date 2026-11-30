import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from downtify import lastfm_history, listening_history, spotify_history
from downtify.activity import ActivityLog
from downtify.listening_history import ListeningStore


def test_activity_record_returns_inserted_id(tmp_path):
    log = ActivityLog(tmp_path / 'activity.db')
    activity_id = log.record('playback', user_id=1, summary='A - T')
    assert isinstance(activity_id, int)
    assert log.entries(user_id=1)['entries'][0]['id'] == activity_id


def test_backfill_activity_is_idempotent_and_user_scoped(tmp_path):
    db = tmp_path / 'activity.db'
    log = ActivityLog(db)
    log.record(
        'playback',
        user_id=1,
        summary='A - T',
        detail={'track': {'title': 'T', 'artist': 'A', 'track_id': 's1'}},
    )
    log.record(
        'playback',
        user_id=2,
        summary='B - U',
        detail={'track': {'title': 'U', 'artist': 'B'}},
    )
    log.record('download', user_id=1, summary='ignored')
    store = ListeningStore(db)
    assert store.backfill_activity(log) == 2
    assert store.backfill_activity(log) == 0
    assert store.stats(user_id=1)['total'] == 1
    assert store.stats(user_id=0)['total'] == 2


def test_forget_user_also_removes_raw_provider_rows(tmp_path):
    db = tmp_path / 'activity.db'
    spotify_history.save_recently_played(
        db,
        [
            {
                'played_at': '2026-11-25T20:15:00Z',
                'spotify_track_id': 's1',
                'track_name': 'T',
                'artist_name': 'A',
            }
        ],
        user_id=1,
    )
    lastfm_history.save_recent_tracks(
        db,
        [
            {
                'played_at': '2026-11-25T21:15:00+00:00',
                'uts': 1795631700,
                'artist_name': 'B',
                'track_name': 'U',
            }
        ],
        user_id=1,
    )
    store = ListeningStore(db)
    spotify_history.link_pending(db, store, user_id=1)
    lastfm_history.link_pending(db, store, user_id=1)
    store.forget_user(1)
    assert spotify_history.count_plays(db) == 0
    assert lastfm_history.count_plays(db) == 0
    assert store.stats(user_id=0)['total'] == 0


def test_stats_period_aggregates_selected_window(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    for source, key, label, offset in (
        ('lastfm', 'old', 'Old', 40),
        ('lastfm', 'medium', 'Medium', 20),
        ('downtify', 'activity:recent', 'Recent', 1),
        ('spotify', 'spotify:today', 'Today', 0),
    ):
        store.link_or_create(
            user_id=1,
            source=source,
            source_key=key,
            played_at=(
                f'{(today - timedelta(days=offset)).isoformat()}T20:15:00Z'
            ),
            title=f'{label} Track',
            artist=f'{label} Artist',
            album=f'{label} Album',
        )

    seven = store.stats(user_id=1, days=7)
    assert seven['total'] == 3
    assert seven['period']['total'] == 1
    assert seven['period']['unique'] == {
        'tracks': 1,
        'artists': 1,
        'albums': 1,
    }
    assert seven['period']['top_tracks'][0]['title'] == 'Recent Track'
    assert seven['period']['top_artists'] == [
        {'artist': 'Recent Artist', 'count': 1, 'rank': 1}
    ]
    assert seven['period']['top_albums'] == [
        {
            'album': 'Recent Album',
            'artist': 'Recent Artist',
            'count': 1,
            'rank': 1,
        }
    ]
    assert [row['title'] for row in seven['period']['recent']] == [
        'Recent Track'
    ]
    assert len(seven['period']['weeks']) == 1
    assert sum(row['count'] for row in seven['period']['weeks']) == 1

    thirty = store.stats(user_id=1, days=30)['period']
    assert thirty['total'] == 2
    assert thirty['unique'] == {'tracks': 2, 'artists': 2, 'albums': 2}
    assert len(thirty['weeks']) == 5
    assert sum(row['count'] for row in thirty['weeks']) == 2
    assert (
        thirty['weeks'][0]['start'] == (today - timedelta(days=29)).isoformat()
    )
    assert thirty['weeks'][-1]['end'] == today.isoformat()

    assert {row['title'] for row in seven['top_tracks']} == {
        'Old Track',
        'Medium Track',
        'Recent Track',
    }
    assert len(seven['recent']) == 3


@pytest.mark.asyncio
async def test_bootstrap_links_all_pending_rows_in_batches(
    tmp_path, monkeypatch
):
    db = tmp_path / 'activity.db'
    rows = [
        {
            'played_at': '2026-11-25T20:15:00Z',
            'spotify_track_id': f's{index}',
            'track_name': f'T{index}',
            'artist_name': 'A',
        }
        for index in range(250)
    ]
    assert spotify_history.save_recently_played(db, rows, user_id=1) == 250
    activity = ActivityLog(db)
    activity.record(
        'playback',
        user_id=1,
        summary='Z - X',
        detail={'track': {'title': 'X', 'artist': 'Z'}},
    )
    store = ListeningStore(db)

    async def no_pause(_seconds):
        return None

    monkeypatch.setattr(listening_history.asyncio, 'sleep', no_pause)
    linked = await listening_history.bootstrap_listening_history(
        activity,
        db,
        store,
        user_id=1,
        batch_size=100,
    )
    assert linked == 250
    # The Spotify-only rows stay stored, but Stats counts only the local play.
    assert spotify_history.count_plays(db) == 250
    stats = store.stats(user_id=1)
    assert stats['total'] == 1
    assert stats['profile']['by_source']['spotify'] == 0


def test_stats_period_supports_all_six_ranges_and_all_time(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    for source, key, offset, hour in (
        ('downtify', 'now', 0, 10),
        ('lastfm', 'l9', 9, 11),
        ('downtify', 'd40', 40, 12),
        ('lastfm', 'l100', 100, 13),
        ('lastfm', 'l200', 200, 14),
        ('lastfm', 'l364', 364, 15),
        ('spotify', 'spotify-only', 0, 16),
    ):
        store.link_or_create(
            user_id=1,
            source=source,
            source_key=key,
            played_at=(
                f'{(today - timedelta(days=offset)).isoformat()}'
                f'T{hour:02d}:15:00Z'
            ),
            title=f'{key} Track',
            artist=f'{key} Artist',
            album=f'{key} Album',
            duration_ms=120000,
        )

    expected = {7: 1, 30: 2, 90: 3, 180: 4, 365: 6, 0: 6}
    for days, count in expected.items():
        stats = store.stats(user_id=1, days=days)
        period = stats['period']
        assert period['days'] == days
        assert period['range'] == ('all' if days == 0 else 'days')
        assert period['total'] == count
        assert period['recent'][0]['title'] == 'now Track'
        assert period['by_source']['spotify'] == 0
        assert all(row['source'] != 'spotify' for row in period['recent'])
        assert stats['track_time']['plays_with_duration'] == count

    oldest = (today - timedelta(days=364)).isoformat()
    finite = store.stats(user_id=1, days=365)
    assert oldest in {row['date'] for row in finite['period']['recent']}
    assert 'l364 Track' in {
        row['title'] for row in finite['period']['top_tracks']
    }
    assert len(finite['period']['weeks']) == 53
    assert (
        sum(week['count'] for week in finite['period']['weeks'])
        == finite['period']['total']
    )

    all_time = store.stats(user_id=1, days=0)
    assert all_time['period']['total'] == all_time['total'] == 6
    assert all_time['period']['by_source'] == {
        'downtify': 2,
        'spotify': 0,
        'lastfm': 4,
    }
    assert all_time['profile']['by_source'] == all_time['period']['by_source']
    assert [row['title'] for row in all_time['period']['recent']] == [
        row['title'] for row in all_time['recent']
    ]
    assert [row['title'] for row in all_time['period']['top_tracks']] == [
        row['title'] for row in all_time['top_tracks']
    ]
    assert all_time['period']['weeks'] == []
    assert all_time['track_time']['seconds'] == 6 * 120


def test_period_trend_buckets_cover_finite_and_all_time(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    for source, key, offset, hour in (
        ('downtify', 'current', 0, 10),
        ('lastfm', 'within-year', 364, 11),
        ('lastfm', 'before-year', 400, 12),
        ('spotify', 'spotify-only', 0, 13),
    ):
        store.link_or_create(
            user_id=1,
            source=source,
            source_key=key,
            played_at=(
                f'{(today - timedelta(days=offset)).isoformat()}'
                f'T{hour:02d}:15:00Z'
            ),
            title=f'{key} Track',
            artist=f'{key} Artist',
        )

    finite_stats = store.stats(user_id=1, days=365)
    finite = finite_stats['period']['trend']
    assert finite['granularity'] == 'week'
    assert sum(row['count'] for row in finite['buckets']) == 2
    assert (
        sum(row['count'] for row in finite['buckets'])
        == finite_stats['period']['total']
    )
    assert (
        finite['buckets'][0]['start']
        == (today - timedelta(days=364)).isoformat()
    )
    today_key = today.isoformat()
    finite_today = next(
        row
        for row in finite['buckets']
        if row['start'] <= today_key <= row['end']
    )
    assert finite_today['count'] == 1

    all_time_stats = store.stats(user_id=1, days=0)
    all_time = all_time_stats['period']['trend']
    assert all_time['granularity'] == 'month'
    assert sum(row['count'] for row in all_time['buckets']) == 3
    assert (
        sum(row['count'] for row in all_time['buckets'])
        == all_time_stats['period']['total']
    )
    assert all_time['buckets'][0]['start'].endswith('-01')
    assert all_time['buckets'][-1]['end'] == today_key
    all_time_today = next(
        row
        for row in all_time['buckets']
        if row['start'] <= today_key <= row['end']
    )
    assert all_time_today['count'] == 1


def test_pattern_detail_all_time_covers_full_history(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    old = today - timedelta(days=200)
    store.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='old-hour',
        played_at=f'{old.isoformat()}T20:15:00Z',
        artist='Old',
        title='Hour',
    )
    store.link_or_create(
        user_id=1,
        source='spotify',
        source_key='spotify-hour',
        played_at=f'{old.isoformat()}T20:30:00Z',
        artist='Spotify',
        title='Hour',
    )

    recent = store.pattern_detail(1, 30, 'hour', 20)
    assert recent['total'] == 0

    all_time = store.pattern_detail(1, 0, 'hour', 20)
    assert all_time['total'] == 1
    assert all_time['by_source']['lastfm'] == 1
    assert all_time['by_source']['spotify'] == 0
    assert all_time['recent'][0]['date'] == old.isoformat()


def test_top_lists_rank_canonical_identity_and_ties(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    plays = (
        ('downtify', 'd1', 'Artist', 'Song', 'Alpha', 10),
        ('downtify', 'd2', 'artist', 'song', 'Alpha', 11),
        ('downtify', 'd3', 'Artist', 'Song', 'Beta', 12),
        ('lastfm', 'l1', 'Other', 'Tune', 'Gamma', 13),
        ('lastfm', 'l2', 'Other', 'Tune', 'Gamma', 14),
        ('spotify', 's1', 'Spotify', 'Only', 'None', 15),
    )
    for source, key, artist, title, album, hour in plays:
        store.link_or_create(
            user_id=1,
            source=source,
            source_key=key,
            played_at=f'{today.isoformat()}T{hour:02d}:00:00Z',
            artist=artist,
            title=title,
            album=album,
        )

    stats = store.stats(user_id=1, days=0)
    for tracks, artists, albums in (
        (
            stats['top_tracks'],
            stats['profile']['top_artists'],
            stats['profile']['top_albums'],
        ),
        (
            stats['period']['top_tracks'],
            stats['period']['top_artists'],
            stats['period']['top_albums'],
        ),
    ):
        # Case variants of artist+title in one album merge into one track;
        # the same artist+title under a different album stays a separate row.
        assert [(row['count'], row['rank']) for row in tracks] == [
            (2, 1),
            (2, 1),
            (1, 3),
        ]
        alpha_songs = [
            row
            for row in tracks
            if row['album'] == 'Alpha' and row['title'].casefold() == 'song'
        ]
        assert len(alpha_songs) == 1
        assert alpha_songs[0]['count'] == 2
        song_albums = sorted({
            row['album'] for row in tracks if row['title'].casefold() == 'song'
        })
        assert song_albums == ['Alpha', 'Beta']

        # Artists group case-insensitively; equal counts share a rank.
        assert [(row['count'], row['rank']) for row in artists] == [
            (3, 1),
            (2, 2),
        ]
        assert [(row['count'], row['rank']) for row in albums] == [
            (2, 1),
            (2, 1),
            (1, 3),
        ]
        assert not any(row.get('title') == 'Only' for row in tracks)


def test_pattern_detail_top_lists_rank_canonical_identity(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    plays = (
        ('a', 'Artist', 'Song', 'Alpha', 1),
        ('b', 'artist', 'song', 'Alpha', 59),
        ('c', 'Other', 'Tune', 'Beta', 20),
        ('d', 'Third', 'Verse', 'Gamma', 40),
    )
    for key, artist, title, album, minute in plays:
        store.link_or_create(
            user_id=1,
            source='downtify',
            source_key=key,
            played_at=f'{today.isoformat()}T20:{minute:02d}:00Z',
            artist=artist,
            title=title,
            album=album,
        )

    detail = store.pattern_detail(1, 0, 'hour', 20)
    assert [(row['count'], row['rank']) for row in detail['top_tracks']] == [
        (2, 1),
        (1, 2),
        (1, 2),
    ]
    assert [(row['count'], row['rank']) for row in detail['top_artists']] == [
        (2, 1),
        (1, 2),
        (1, 2),
    ]
    assert detail['top_tracks'][0]['album'] == 'Alpha'


def test_top_lists_rank_tied_same_summary_deterministic_order(tmp_path):
    store = ListeningStore(tmp_path / 'activity.db')
    today = datetime.now(timezone.utc).date()
    # Same artist+title under three albums, all tied on count and summary.
    for album, minute in (('z', 1), ('a', 20), ('m', 40)):
        store.link_or_create(
            user_id=1,
            source='downtify',
            source_key=album,
            played_at=f'{today.isoformat()}T20:{minute:02d}:00Z',
            artist='Artist',
            title='Song',
            album=album,
        )

    tracks = store.stats(user_id=1, days=0)['top_tracks']
    assert [row['album'] for row in tracks] == ['a', 'm', 'z']
    assert [row['rank'] for row in tracks] == [1, 1, 1]

    detail = store.pattern_detail(1, 0, 'hour', 20)
    assert [row['album'] for row in detail['top_tracks']] == ['a', 'm', 'z']
    assert [row['rank'] for row in detail['top_tracks']] == [1, 1, 1]


def test_lastfm_loved_and_mbid_counts_follow_all_time_window(tmp_path):
    db = tmp_path / 'activity.db'
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=200)
    lastfm_history.save_recent_tracks(
        db,
        [
            {
                'played_at': now.isoformat(),
                'uts': int(now.timestamp()),
                'artist_name': 'New',
                'track_name': 'Now',
                'mbid': 'mbid-new',
                'raw_item': {'name': 'Now', 'loved': '1'},
            },
            {
                'played_at': old.isoformat(),
                'uts': int(old.timestamp()),
                'artist_name': 'Old',
                'track_name': 'Then',
                'mbid': 'mbid-old',
                'raw_item': {'name': 'Then', 'loved': '1'},
            },
        ],
        user_id=1,
    )
    store = ListeningStore(db)
    lastfm_history.link_pending(db, store, user_id=1)

    recent = store.stats(user_id=1, days=30)['lastfm']
    all_time = store.stats(user_id=1, days=0)['lastfm']

    assert (recent['loved_plays'], recent['mbid_plays']) == (1, 1)
    assert (all_time['loved_plays'], all_time['mbid_plays']) == (2, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize('legacy_empty_key', [False, True])
async def test_bootstrap_reconciles_legacy_lastfm_linked_row(
    tmp_path, monkeypatch, legacy_empty_key
):
    db = tmp_path / 'activity.db'
    store = ListeningStore(db)
    event_id, _ = store.link_or_create(
        user_id=1,
        source='spotify',
        source_key='spotify:1',
        played_at='2026-11-25T20:15:00Z',
        artist='Spotify Artist',
        title='Spotify Title',
        album='Spotify Album',
        duration_ms=180000,
        context='spotify:playlist:abc',
        context_type='playlist',
    )
    lastfm_history.save_recent_tracks(
        db,
        [
            {
                'played_at': '2026-11-25T20:18:00+00:00',
                'uts': 1795633080,
                'artist_name': 'Last.fm Artist',
                'track_name': 'Last.fm Title',
                'album_name': 'Last.fm Album',
            }
        ],
        user_id=1,
    )
    with sqlite3.connect(db) as conn:
        raw_key = conn.execute(
            'SELECT source_key FROM lastfm_recent_tracks'
        ).fetchone()[0]
        conn.execute(
            'INSERT INTO listening_event_sources (event_id, source, source_key) '
            'VALUES (?, ?, ?)',
            (event_id, 'lastfm', '' if legacy_empty_key else raw_key),
        )
        conn.execute(
            'UPDATE lastfm_recent_tracks SET listening_event_id=?', (event_id,)
        )
    activity = ActivityLog(db)

    async def no_pause(_seconds):
        return None

    monkeypatch.setattr(listening_history.asyncio, 'sleep', no_pause)
    linked = await listening_history.bootstrap_listening_history(
        activity, db, store, user_id=1
    )

    assert linked == 0
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            'SELECT source, source_key, played_at, title, artist, album, '
            'duration_ms, context, context_type FROM listening_events WHERE id=?',
            (event_id,),
        ).fetchone()
    assert row == (
        'lastfm',
        raw_key,
        '2026-11-25T20:18:00+00:00',
        'Last.fm Title',
        'Last.fm Artist',
        'Last.fm Album',
        0,
        '',
        '',
    )
