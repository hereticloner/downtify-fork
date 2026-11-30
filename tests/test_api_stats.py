"""Stats endpoint (TDD, offline): library + download + playback numbers.

Aggregates from existing stores only: track index (library size),
playlist batch store (batches), activity log (downloads & playback),
likes, and the plays the Spotify history import mirrored. No new tables.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import main
from downtify import api, lastfm_history, spotify_context, spotify_history
from downtify import stats as stats_mod
from downtify.activity import ActivityLog


@pytest.fixture
def client(tmp_path, monkeypatch):
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'index.html').write_text('<html>Downtify</html>')
    downloads = tmp_path / 'downloads'
    downloads.mkdir()
    monkeypatch.setattr(main, 'DOWNLOAD_DIR', downloads)
    monkeypatch.setattr(main, 'DATABASE_DIR', tmp_path / 'data')
    monkeypatch.setattr(main, 'WEB_GUI_LOCATION', str(web))
    for name in (
        'auth',
        'activity',
        'identity',
        'downloader',
        'settings',
        'metadata_cache',
        'track_index',
        'download_jobs',
        'playlist_batch_store',
    ):
        monkeypatch.setattr(api.state, name, getattr(api.state, name))
    monkeypatch.setattr(api.state, 'download_jobs', {})
    app = TestClient(main.build_app(), base_url='http://testserver')
    app.post(
        '/api/auth/login', json={'username': 'admin', 'password': 'downtify'}
    )
    app.downloads = downloads
    return app


def test_stats_counts_downtify_play_in_canonical_history(client):
    response = client.post(
        '/api/activity/playback',
        json={
            'player': 'web',
            'state': 'playing',
            'track': {
                'file': 'A - T.mp3',
                'title': 'T',
                'artist': 'A',
                'duration': 100,
            },
            'position': 0,
        },
    )
    assert response.status_code == 200, response.text
    data = client.get('/api/stats').json()['playback']
    assert data['total'] == 1
    assert data['recent'][0]['source'] == 'downtify'
    assert data['measured']['plays'] == 1
    assert data['measured']['seconds'] == 0


def test_stats_excludes_spotify_only_without_faking_measured_time(client):
    listening = api.state.listening
    listening.link_or_create(
        user_id=1,
        source='spotify',
        source_key='s1',
        played_at='2026-11-25T20:15:00Z',
        artist='A',
        title='T',
    )
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='l1',
        played_at='2026-11-25T21:15:00Z',
        artist='B',
        title='U',
    )
    data = client.get('/api/stats').json()['playback']
    assert data['total'] == 1
    assert {row['source'] for row in data['recent']} == {'lastfm'}
    assert data['measured']['seconds'] == 0
    assert data['measured']['plays'] == 0


def test_stats_period_aggregates_follow_selected_window(client):
    listening = api.state.listening
    today = datetime.now(timezone.utc).date()
    for source, key, offset in (
        ('lastfm', 'l7', 0),
        ('lastfm', 'l30', 8),
        ('downtify', 'd90', 40),
    ):
        listening.link_or_create(
            user_id=1,
            source=source,
            source_key=key,
            played_at=f'{(today - timedelta(days=offset)).isoformat()}T20:15:00Z',
            artist=source,
            title=key,
        )

    seven = client.get('/api/stats', params={'days': 7}).json()['playback']
    thirty = client.get('/api/stats', params={'days': 30}).json()['playback']
    ninety = client.get('/api/stats', params={'days': 90}).json()['playback']

    assert [
        seven['period']['total'],
        thirty['period']['total'],
        ninety['period']['total'],
    ] == [1, 2, 3]
    assert seven['total'] == thirty['total'] == ninety['total'] == 3
    assert ninety['period']['by_source'] == {
        'downtify': 1,
        'spotify': 0,
        'lastfm': 2,
    }


def test_stats_endpoint_accepts_six_ranges_and_all_time(client):
    listening = api.state.listening
    today = datetime.now(timezone.utc).date()
    for source, key, offset in (
        ('downtify', 'now', 0),
        ('lastfm', 'l8', 8),
        ('lastfm', 'l40', 40),
        ('lastfm', 'l100', 100),
        ('lastfm', 'l200', 200),
        ('lastfm', 'l364', 364),
        ('lastfm', 'l400', 400),
        ('spotify', 'spotify-only', 0),
    ):
        listening.link_or_create(
            user_id=1,
            source=source,
            source_key=key,
            played_at=(
                f'{(today - timedelta(days=offset)).isoformat()}T20:15:00Z'
            ),
            artist=source,
            title=key,
        )

    def playback(days):
        return client.get('/api/stats', params={'days': days}).json()[
            'playback'
        ]

    seven = playback(7)
    thirty = playback(30)
    ninety = playback(90)
    one_eighty = playback(180)
    three_sixty_five = playback(365)
    all_time = playback(0)

    assert [
        data['period']['total']
        for data in (seven, thirty, ninety, one_eighty, three_sixty_five)
    ] == [1, 2, 3, 4, 6]
    assert [
        data['period']['days']
        for data in (
            seven,
            thirty,
            ninety,
            one_eighty,
            three_sixty_five,
            all_time,
        )
    ] == [7, 30, 90, 180, 365, 0]
    assert all(
        data['period']['range'] == 'days'
        for data in (seven, thirty, ninety, one_eighty, three_sixty_five)
    )
    assert all_time['period']['range'] == 'all'
    assert all_time['period']['total'] == all_time['total'] == 7
    assert all_time['period']['by_source'] == {
        'downtify': 1,
        'spotify': 0,
        'lastfm': 6,
    }
    assert (today - timedelta(days=364)).isoformat() in {
        row['date'] for row in three_sixty_five['period']['recent']
    }
    assert (
        sum(week['count'] for week in three_sixty_five['period']['weeks'])
        == three_sixty_five['period']['total']
    )
    assert 'spotify-only' not in {
        row['title'] for row in all_time['period']['recent']
    }


def test_stats_endpoint_unknown_day_value_falls_back_to_30(client):
    period = client.get('/api/stats', params={'days': 15}).json()['playback'][
        'period'
    ]
    assert period['days'] == 30
    assert period['range'] == 'days'


def test_stats_empty_activity_all_time_period_has_range(client, monkeypatch):
    monkeypatch.setattr(api.state, 'activity', None)
    period = client.get('/api/stats', params={'days': 0}).json()['playback'][
        'period'
    ]
    assert period['days'] == 0
    assert period['range'] == 'all'


def test_stats_exposes_all_time_listening_profile(client):
    listening = api.state.listening
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='api-profile:s1',
        played_at='2026-10-08T10:00:00Z',
        artist='Artist A',
        title='Track A',
        album='Album A',
    )
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='api-profile:l1',
        played_at='2026-11-20T10:00:00Z',
        artist='Artist A',
        title='Track B',
        album='Album A',
    )

    playback = client.get('/api/stats').json()['playback']

    assert playback['total'] == 2
    assert playback['profile']['unique'] == {
        'tracks': 2,
        'artists': 1,
        'albums': 1,
    }
    assert playback['profile']['by_source'] == {
        'downtify': 0,
        'spotify': 0,
        'lastfm': 2,
    }
    assert playback['profile']['top_artists'] == [
        {'artist': 'Artist A', 'count': 2, 'rank': 1}
    ]
    assert playback['profile']['top_albums'] == [
        {'album': 'Album A', 'artist': 'Artist A', 'count': 2, 'rank': 1}
    ]
    assert len(playback['profile']['weeks']) == 4
    assert playback['top_tracks'][0]['artist'] == 'Artist A'
    assert playback['recent'][0]['title'] == 'Track B'


def test_stats_empty_activity_has_empty_listening_profile(client, monkeypatch):
    monkeypatch.setattr(api.state, 'activity', None)

    profile = client.get('/api/stats').json()['playback']['profile']

    assert not profile['first_at']
    assert not profile['last_at']
    assert profile['unique'] == {'tracks': 0, 'artists': 0, 'albums': 0}
    assert profile['by_source'] == {
        'downtify': 0,
        'spotify': 0,
        'lastfm': 0,
    }
    assert profile['top_artists'] == []
    assert profile['top_albums'] == []
    assert len(profile['weeks']) == 4
    assert sum(row['count'] for row in profile['weeks']) == 0


def test_activity_only_stats_builds_structured_listening_profile(tmp_path):
    activity = ActivityLog(tmp_path / 'activity.db')
    activity.record(
        'playback',
        user_id=1,
        summary='Artist A - Track A',
        detail={
            'track': {
                'artist': 'Artist A',
                'title': 'Track A',
                'album': 'Album A',
            }
        },
    )

    data = stats_mod.build_stats(
        activity=activity,
        track_count=0,
        user_id=1,
        days=30,
    )['playback']

    assert data['total'] == 1
    assert data['profile']['unique'] == {
        'tracks': 1,
        'artists': 1,
        'albums': 1,
    }
    assert data['profile']['by_source'] == {
        'downtify': 1,
        'spotify': 0,
        'lastfm': 0,
    }
    assert data['top_tracks'][0]['artist'] == 'Artist A'
    assert data['recent'][0]['title'] == 'Track A'
    assert data['period']['total'] == 1
    assert data['period']['by_source'] == {
        'downtify': 1,
        'spotify': 0,
        'lastfm': 0,
    }


def test_stats_date_query_rejects_invalid_dates(client):
    for value in ('2026-02-30', 'not-a-date', '2026-11-20T00:00:00Z'):
        assert (
            client.get('/api/stats', params={'date': value}).status_code == 400
        )


def test_stats_selected_day_is_not_limited_to_recent_page(client):
    listening = api.state.listening
    today = datetime.now(timezone.utc).date()
    older = today - timedelta(days=2)
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='older',
        played_at=f'{older.isoformat()}T20:15:00Z',
        artist='Old',
        title='Play',
    )
    for index in range(stats_mod.PLAYBACK_RECENT_LIMIT):
        listening.link_or_create(
            user_id=1,
            source='lastfm',
            source_key=f'newer:{index}',
            played_at=f'{today.isoformat()}T20:15:00Z',
            artist='New',
            title=f'Play {index}',
        )

    playback = client.get(
        '/api/stats', params={'date': older.isoformat()}
    ).json()['playback']

    assert len(playback['recent']) == stats_mod.PLAYBACK_RECENT_LIMIT
    assert all(row['date'] != older.isoformat() for row in playback['recent'])
    assert playback['day']['date'] == older.isoformat()
    assert playback['day']['total'] == 1
    assert [row['summary'] for row in playback['day']['plays']] == [
        'Old - Play'
    ]


def test_stats_without_date_has_empty_day_object(client):
    assert client.get('/api/stats').json()['playback']['day'] == {
        'date': '',
        'total': 0,
        'plays': [],
    }


def test_best_day_is_the_older_maximum_not_the_newest_active_day(client):
    listening = api.state.listening
    today = datetime.now(timezone.utc).date()
    older = today - timedelta(days=10)
    for index in range(40):
        listening.link_or_create(
            user_id=1,
            source='lastfm',
            source_key=f'older:{index}',
            played_at=f'{older.isoformat()}T20:15:00Z',
            artist='A',
            title=f'T{index}',
        )
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='newest',
        played_at=f'{today.isoformat()}T20:15:00Z',
        artist='B',
        title='Newest',
    )

    assert client.get('/api/stats').json()['playback']['best_day'] == {
        'date': older.isoformat(),
        'count': 40,
    }


def test_lastfm_detail_survives_malformed_raw_json(client):
    db_path = main.DATABASE_DIR / 'downtify_activity.db'
    now = datetime.now(timezone.utc)
    lastfm_history.save_recent_tracks(
        db_path,
        [
            {
                'played_at': now.isoformat(),
                'uts': int(now.timestamp()),
                'artist_name': 'A',
                'track_name': 'T',
                'raw_item': {'name': 'T'},
            }
        ],
        user_id=1,
    )
    lastfm_history.link_pending(db_path, api.state.listening, user_id=1)
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE lastfm_recent_tracks SET raw_json='not-json'")

    response = client.get('/api/stats')

    assert response.status_code == 200, response.text
    assert response.json()['playback']['lastfm']['loved_plays'] == 0


def test_lastfm_loved_and_mbid_counts_are_scoped(client):
    second = api.state.auth.users.create('second', 'second-password')
    db_path = main.DATABASE_DIR / 'downtify_activity.db'
    now = datetime.now(timezone.utc)
    lastfm_history.save_recent_tracks(
        db_path,
        [
            {
                'played_at': now.isoformat(),
                'uts': int(now.timestamp()),
                'artist_name': 'B',
                'track_name': 'U',
                'mbid': 'mbid-2',
                'raw_item': {'name': 'U', 'loved': '1'},
            }
        ],
        user_id=second['id'],
    )
    lastfm_history.link_pending(
        db_path, api.state.listening, user_id=second['id']
    )

    personal = client.get('/api/stats').json()['playback']['lastfm']
    server = client.get('/api/stats', params={'scope': 'server'}).json()[
        'playback'
    ]['lastfm']

    assert (personal['loved_plays'], personal['mbid_plays']) == (0, 0)
    assert (server['loved_plays'], server['mbid_plays']) == (1, 1)


def test_stats_context_labels_are_cache_only(client, monkeypatch):
    db_path = main.DATABASE_DIR / 'downtify_activity.db'
    api.state.listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='context-label',
        played_at='2026-11-25T20:15:00Z',
        artist='A',
        title='T',
        context='spotify:playlist:abc',
        context_type='playlist',
    )
    spotify_context.cache_name(
        db_path, 'spotify:playlist:abc', 'Cached Playlist'
    )

    def no_network(*args, **kwargs):
        raise AssertionError('Stats must not call Spotify')

    monkeypatch.setattr('httpx.request', no_network)

    data = client.get('/api/stats').json()['playback']

    assert data['context_labels'] == {
        'spotify:playlist:abc': 'Cached Playlist'
    }


def test_stats_pattern_query_returns_exact_detail_and_detail_labels(
    client, monkeypatch
):
    db_path = main.DATABASE_DIR / 'downtify_activity.db'
    today = datetime.now(timezone.utc).date().isoformat()
    api.state.listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='pattern-context',
        played_at=f'{today}T14:15:00Z',
        artist='A',
        title='T',
        context='spotify:playlist:pattern-only',
        context_type='playlist',
    )
    spotify_context.cache_name(
        db_path, 'spotify:playlist:pattern-only', 'Pattern Playlist'
    )
    monkeypatch.setattr(
        api.state.listening,
        'stats',
        lambda *args, **kwargs: {
            'total': 0,
            'top_tracks': [],
            'daily': [],
            'recent': [],
            'top_contexts': [],
        },
    )

    playback = client.get(
        '/api/stats', params={'pattern': 'hour', 'bucket': 14}
    ).json()['playback']

    assert playback['pattern_detail']['total'] == 1
    assert playback['context_labels'] == {
        'spotify:playlist:pattern-only': 'Pattern Playlist'
    }


def test_stats_pattern_query_validates_kind_and_bucket(client):
    for params in (
        {'pattern': 'hour'},
        {'bucket': 14},
        {'pattern': 'month', 'bucket': 1},
        {'pattern': 'hour', 'bucket': 24},
        {'pattern': 'weekday', 'bucket': 7},
        {'pattern': 'hour', 'bucket': 'nope'},
    ):
        assert client.get('/api/stats', params=params).status_code == 400


def test_stats_empty_activity_has_empty_pattern_detail(client, monkeypatch):
    monkeypatch.setattr(api.state, 'activity', None)

    playback = client.get(
        '/api/stats', params={'pattern': 'hour', 'bucket': 14}
    ).json()['playback']

    assert playback['pattern_detail'] == {
        'kind': '',
        'bucket': None,
        'total': 0,
        'by_source': {'downtify': 0, 'spotify': 0, 'lastfm': 0},
        'top_tracks': [],
        'top_artists': [],
        'recent': [],
        'truncated': False,
    }


def test_stats_empty_activity_has_empty_context_labels(client, monkeypatch):
    monkeypatch.setattr(api.state, 'activity', None)

    assert client.get('/api/stats').json()['playback']['context_labels'] == {}


def test_downtify_spotify_lastfm_same_play_is_one_event(client):
    listening = api.state.listening
    listening.link_or_create(
        user_id=1,
        source='downtify',
        source_key='activity:1',
        played_at='2026-11-25T20:15:00Z',
        artist='A',
        title='T',
        spotify_track_id='s1',
    )
    listening.link_or_create(
        user_id=1,
        source='spotify',
        source_key='spotify:1',
        played_at='2026-11-25T20:15:01Z',
        artist='A',
        title='T',
        spotify_track_id='s1',
    )
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='lastfm:1',
        played_at='2026-11-25T20:18:00Z',
        artist='A',
        title='T',
    )
    data = client.get('/api/stats').json()['playback']
    assert data['total'] == 1
    assert data['recent'][0]['source'] == 'downtify'


def test_canonical_history_is_user_scoped_and_server_total_is_admin_only(
    client,
):
    second = api.state.auth.users.create('second', 'second-password')
    _device, token = api.state.auth.create_device(
        'second phone', user_id=second['id']
    )
    api.state.listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='s1',
        played_at='2026-11-25T20:15:00Z',
        artist='A',
        title='T',
    )
    api.state.listening.link_or_create(
        user_id=second['id'],
        source='lastfm',
        source_key='l1',
        played_at='2026-11-25T21:15:00Z',
        artist='B',
        title='U',
    )
    assert client.get('/api/stats').json()['playback']['total'] == 1
    assert (
        client.get('/api/stats', params={'scope': 'server'}).json()[
            'playback'
        ]['total']
        == 2
    )
    forbidden = client.get(
        '/api/stats',
        params={'scope': 'server'},
        headers={'Authorization': f'Bearer {token}'},
    )
    assert forbidden.status_code == 403


def test_priority_upgrade_moves_heatmap_to_the_correct_day(client):
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    listening = api.state.listening
    listening.link_or_create(
        user_id=1,
        source='lastfm',
        source_key='l1',
        played_at=f'{today.isoformat()}T00:00:30Z',
        artist='A',
        title='T',
    )
    listening.link_or_create(
        user_id=1,
        source='downtify',
        source_key='activity:1',
        played_at=f'{yesterday.isoformat()}T23:58:00Z',
        artist='A',
        title='T',
    )
    counts = {
        row['date']: row['count']
        for row in client.get('/api/stats').json()['playback']['heatmap']
    }
    assert counts[today.isoformat()] == 0
    assert counts[yesterday.isoformat()] == 1


def test_stats_measured_metrics_are_user_scoped(client):
    first = api.state.auth.users.create('first', 'first-password')
    second = api.state.auth.users.create('second', 'second-password')
    _first_device, first_token = api.state.auth.create_device(
        'first phone', user_id=first['id']
    )
    _second_device, second_token = api.state.auth.create_device(
        'second phone', user_id=second['id']
    )
    for headers, username, count in (
        ({'Authorization': f'Bearer {first_token}'}, 'first', 1),
        ({'Authorization': f'Bearer {second_token}'}, 'second', 2),
    ):
        for index in range(count):
            response = client.post(
                '/api/activity/playback',
                json={
                    'player': 'app',
                    'state': 'playing',
                    'track': {
                        'file': f'A - {username}-{index}.mp3',
                        'duration': 100,
                    },
                    'position': 0,
                },
                headers=headers,
            )
            assert response.status_code == 200, response.text

    personal = client.get(
        '/api/stats', headers={'Authorization': f'Bearer {first_token}'}
    )
    assert personal.status_code == 200, personal.text
    assert personal.json()['playback']['measured']['plays'] == 1

    server = client.get('/api/stats', params={'scope': 'server'})
    assert server.status_code == 200, server.text
    assert server.json()['playback']['measured']['plays'] == 3

    forbidden = client.get(
        '/api/stats',
        params={'scope': 'server'},
        headers={'Authorization': f'Bearer {first_token}'},
    )
    assert forbidden.status_code == 403


def test_stats_endpoint_shape_with_empty_stores(client):
    resp = client.get('/api/stats')
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert set(data) >= {
        'library',
        'downloads',
        'playback',
        'spotify',
    }
    assert isinstance(data['library']['likes'], int)
    assert isinstance(data['library']['tracks'], int)
    assert isinstance(data['downloads']['total'], int)
    assert isinstance(data['downloads']['last_30_days'], int)
    assert isinstance(data['playback']['total'], int)
    assert isinstance(data['playback']['top_tracks'], list)
    assert isinstance(data['spotify']['recent'], list)
    assert isinstance(data['spotify']['play_count'], int)


def test_stats_counts_activity_kinds(client):
    """Downloads and playback are read from the activity log."""

    log = api.state.activity
    assert log is not None
    log.record('download', user_id=1, summary='Song A')
    log.record('download', user_id=1, summary='Song B')
    log.record('playback', user_id=1, summary='Song A')
    _sync_activity()
    resp = client.get('/api/stats')
    data = resp.json()
    assert data['downloads']['total'] >= 2
    assert data['playback']['total'] >= 1
    assert data['playback']['top_tracks'][0]['summary'] == 'Song A'


def test_stats_reports_mirrored_spotify_plays(client, monkeypatch):
    """The plays the history import stored ride along in `spotify`."""

    seen: dict[str, object] = {}

    def fake_recent(db_path, limit=50):
        seen['db_path'] = db_path
        seen['limit'] = limit
        return [
            {
                'played_at': '2026-10-12T21:15:00+00:00',
                'artist_name': 'The Night Owls',
                'track_name': 'Do I Still Recall',
                'album_name': 'Night Owls',
                'spotify_track_id': 'abc',
                'duration_ms': 201000,
                'synced_at': '2026-10-13T00:00:00+00:00',
            },
            {
                'played_at': '2026-10-12T20:58:00+00:00',
                'artist_name': 'Blue Static',
                'track_name': 'Long Way Down',
            },
        ]

    monkeypatch.setattr(
        spotify_history, 'get_recent_from_spotify', fake_recent
    )
    monkeypatch.setattr(spotify_history, 'count_plays', lambda db_path: 12)

    data = client.get('/api/stats').json()

    assert Path(seen['db_path']).name == 'downtify_activity.db'
    assert data['spotify']['play_count'] == 12
    assert data['spotify']['recent'][0] == {
        'played_at': '2026-10-12T21:15:00+00:00',
        'artist_name': 'The Night Owls',
        'track_name': 'Do I Still Recall',
        'album_name': 'Night Owls',
    }
    assert data['spotify']['recent'][1]['track_name'] == 'Long Way Down'


def test_stats_caps_the_spotify_panel_at_ten(client, monkeypatch):
    """The store keeps a page of fifty; the response lists ten."""

    rows = [
        {
            'played_at': f'2026-10-12T21:{minute:02d}:00+00:00',
            'artist_name': 'Blue Static',
            'track_name': f'Song {minute}',
        }
        for minute in range(12)
    ]
    monkeypatch.setattr(
        spotify_history, 'get_recent_from_spotify', lambda db, limit=50: rows
    )
    data = client.get('/api/stats').json()
    recent = data['spotify']['recent']
    assert len(recent) == 10
    assert recent[0] == {**rows[0], 'album_name': ''}
    assert recent[-1]['track_name'] == 'Song 9'
    # Never fewer than the list itself shows.
    assert data['spotify']['play_count'] == 10


def test_stats_spotify_survives_a_broken_history_store(client, monkeypatch):
    """A history store that cannot be read is an empty panel, not a 500."""

    def boom(*args, **kwargs):
        raise sqlite3.OperationalError('no such table')

    monkeypatch.setattr(spotify_history, 'get_recent_from_spotify', boom)
    resp = client.get('/api/stats')
    assert resp.status_code == 200, resp.text
    assert resp.json()['spotify'] == {'recent': [], 'play_count': 0}


# ── the listening heatmap ──────────────────────────────────────────────────


def _sync_activity() -> None:
    api.state.listening.backfill_activity(api.state.activity)


def _record_on(kind: str, day: date, summary: str = 'Song') -> None:
    """An activity entry stamped on *day* rather than on now."""

    with sqlite3.connect(main.DATABASE_DIR / 'downtify_activity.db') as conn:
        conn.execute(
            'INSERT INTO activity (at, user_id, username, kind, summary, '
            'detail_json, client, ip) '
            "VALUES (?, 1, 'admin', ?, ?, '{}', 'test', '')",
            (f'{day.isoformat()}T20:00:00+00:00', kind, summary),
        )


def test_stats_ships_a_dense_year_of_heatmap_days(client):
    """Every day of the retained window, so the grid has no holes."""

    data = client.get('/api/stats').json()
    heatmap = data['playback']['heatmap']
    assert len(heatmap) == stats_mod.HEATMAP_WEEKS * 7

    today = datetime.now(timezone.utc).date()
    # Oldest first, ending today.
    assert heatmap[-1]['date'] == today.isoformat()
    assert (
        heatmap[0]['date']
        == (today - timedelta(days=len(heatmap) - 1)).isoformat()
    )
    assert all(set(day) == {'date', 'count'} for day in heatmap)
    assert all(isinstance(day['count'], int) for day in heatmap)

    # Nothing played yet: no streak, and no busiest day to name.
    assert data['playback']['streak_days'] == 0
    assert data['playback']['best_day'] == {'date': '', 'count': 0}


def test_stats_heatmap_counts_the_plays_of_each_day(client):
    """Counts plays per day - downloads don't colour the grid."""

    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    before_that = today - timedelta(days=2)
    for _ in range(3):
        _record_on('playback', yesterday)
    _record_on('playback', before_that)
    _record_on('download', today)

    _sync_activity()
    data = client.get('/api/stats').json()
    counts = {d['date']: d['count'] for d in data['playback']['heatmap']}
    assert counts[yesterday.isoformat()] == 3
    assert counts[before_that.isoformat()] == 1
    assert counts[today.isoformat()] == 0
    assert data['playback']['best_day'] == {
        'date': yesterday.isoformat(),
        'count': 3,
    }
    # A today still to come doesn't break the run: yesterday and the
    # day before it are two days in a row.
    assert data['playback']['streak_days'] == 2


def test_stats_streak_counts_today_when_there_were_plays(client):
    today = datetime.now(timezone.utc).date()
    for offset in range(4):
        _record_on('playback', today - timedelta(days=offset))

    _sync_activity()
    data = client.get('/api/stats').json()
    assert data['playback']['streak_days'] == 4


# ── where a play came from ──────────────────────────────────────────────────


def _play_from(day: date, summary: str, context: str, kind: str = 'playlist'):
    """A playback entry whose queue came from a named playlist."""

    with sqlite3.connect(main.DATABASE_DIR / 'downtify_activity.db') as conn:
        conn.execute(
            'INSERT INTO activity (at, user_id, username, kind, summary, '
            "detail_json, client, ip) VALUES (?, 1, 'admin', "
            "'playback', ?, ?, 'test', '')",
            (
                f'{day.isoformat()}T20:00:00+00:00',
                summary,
                json.dumps({
                    'track': {
                        'title': summary,
                        'context': context,
                        'context_type': kind,
                    }
                }),
            ),
        )


def test_stats_reports_the_queue_a_play_came_from(client):
    """The recent panel says which playlist the play was served from."""

    today = datetime.now(timezone.utc).date()
    _play_from(today, 'Roads', 'Chill Deploy')
    _play_from(today, 'Dummy', 'Chill Deploy')
    _play_from(today, 'Roads', 'Gece')

    _sync_activity()
    recent = client.get('/api/stats').json()['playback']['recent']
    assert len(recent) == 3
    assert {r['context'] for r in recent} == {'Chill Deploy', 'Gece'}
    assert all(r['date'] == today.isoformat() for r in recent)
    assert all(r['at'].startswith(today.isoformat()) for r in recent)
    assert {r['summary'] for r in recent} == {'Roads', 'Dummy'}


def test_stats_counts_the_queues_played_most(client):
    """The same plays, grouped by the queue that served them."""

    today = datetime.now(timezone.utc).date()
    _play_from(today, 'A', 'Chill Deploy')
    _play_from(today, 'B', 'Chill Deploy')
    _play_from(today, 'C', 'Gece')
    # A play with no queue at all (a bare library play) isn't a queue.
    with sqlite3.connect(main.DATABASE_DIR / 'downtify_activity.db') as conn:
        conn.execute(
            'INSERT INTO activity (at, user_id, username, kind, summary, '
            "detail_json, client, ip) VALUES (?, 1, 'admin', 'playback', "
            "'D', ?, 'test', '')",
            (f'{today.isoformat()}T20:00:00+00:00', '{}'),
        )

    _sync_activity()
    contexts = client.get('/api/stats').json()['playback']['top_contexts']
    assert contexts[0] == {'context': 'Chill Deploy', 'count': 2}
    assert contexts[1] == {'context': 'Gece', 'count': 1}


def test_stats_recent_plays_are_capped(client):
    """The panel lists a page of plays, not the whole retained year."""

    today = datetime.now(timezone.utc).date()
    for n in range(stats_mod.PLAYBACK_RECENT_LIMIT + 10):
        _play_from(today, f'Song {n}', 'Chill Deploy')

    _sync_activity()
    recent = client.get('/api/stats').json()['playback']['recent']
    assert len(recent) == stats_mod.PLAYBACK_RECENT_LIMIT


def test_stats_survives_a_playback_entry_without_detail(client):
    """An entry the log wrote with no detail is still a play, not a 500."""

    with sqlite3.connect(main.DATABASE_DIR / 'downtify_activity.db') as conn:
        conn.execute(
            'INSERT INTO activity (at, user_id, username, kind, summary, '
            "detail_json, client, ip) VALUES ('2026-10-12T20:00:00+00:00', "
            "1, 'admin', 'playback', 'Song A', 'not json', 'test', '')"
        )

    _sync_activity()
    resp = client.get('/api/stats')
    assert resp.status_code == 200, resp.text
    recent = resp.json()['playback']['recent']
    assert recent[0]['summary'] == 'Song A'
    assert not recent[0]['context']


# ── the two builders, on a fixed clock ─────────────────────────────────────


def test_heatmap_counts_one_entry_per_day_oldest_first():
    entries = [
        {'at': '2026-10-11T08:00:00+00:00'},
        {'at': '2026-10-11T21:00:00+00:00'},
        {'at': '2026-10-09T08:00:00+00:00'},
    ]
    days = stats_mod.build_activity_heatmap(
        entries, weeks=2, today=date(2026, 10, 12)
    )
    assert len(days) == 14
    assert days[0]['date'] == '2026-09-29'
    assert days[-1] == {'date': '2026-10-12', 'count': 0}
    assert days[-2] == {'date': '2026-10-11', 'count': 2}
    assert days[-4] == {'date': '2026-10-09', 'count': 1}


def test_heatmap_never_promises_more_days_than_the_log_keeps():
    """A wider ask than the activity log retains is capped at retention."""

    days = stats_mod.build_activity_heatmap(
        [], weeks=500, today=date(2026, 10, 12)
    )
    assert stats_mod.HEATMAP_WEEKS == 52
    assert len(days) == 52 * 7


def test_streak_counts_back_from_today_but_stops_at_a_gap():
    today = date(2026, 10, 12)
    played = [
        {'at': f'{(today - timedelta(days=n)).isoformat()}T20:00:00+00:00'}
        for n in range(3)
    ]
    assert stats_mod.build_listening_streak(played, today=today) == 3
    # Yesterday and the day before it are still consecutive.
    assert stats_mod.build_listening_streak(played[1:], today=today) == 2
    # Nothing for two days is a finished streak, not one about to start.
    assert stats_mod.build_listening_streak([], today=today) == 0
