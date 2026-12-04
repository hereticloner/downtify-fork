"""Monitor preview: what a check would download, without downloading."""

from __future__ import annotations

import asyncio

from downtify import monitor
from downtify.monitor import MonitoredPlaylist, preview_watch


def _playlist(**overrides) -> MonitoredPlaylist:
    base = dict(
        id=1,
        spotify_id='PL1',
        name='Road Trip',
        url='https://music.youtube.com/playlist?list=PL1',
        interval_minutes=60,
        enabled=True,
        last_checked=None,
        last_track_count=0,
    )
    base.update(overrides)
    return MonitoredPlaylist(**base)


class _DB:
    def __init__(self, known: dict | None = None) -> None:
        self.known = known or {}

    def get_track_filenames(self, playlist_id):
        return self.known

    @staticmethod
    def get_seen_album_ids(playlist_id):
        return set()


def test_preview_lists_the_tracks_a_check_would_download(monkeypatch):
    tracks = [
        {'song_id': 'a', 'name': 'Song A', 'artists': ['Artist A']},
        {'song_id': 'b', 'name': 'Song B', 'artists': ['Artist B']},
        {'song_id': 'c', 'name': 'Known', 'artists': ['Artist C']},
    ]
    monkeypatch.setattr(
        monitor.providers,
        'playlist_tracks_from_id',
        lambda _id: tracks,
    )

    result = asyncio.run(
        preview_watch(
            _playlist(),
            _DB(known={'c': 'Artist C/Album/Artist C - Known.mp3'}),
            downloader=None,
        )
    )

    assert result['kind'] == monitor.KIND_PLAYLIST
    assert [t['song_id'] for t in result['tracks']] == ['a', 'b']


def test_preview_makes_no_writes(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(
        monitor.providers,
        'playlist_tracks_from_id',
        lambda _id: [{'song_id': 'a', 'name': 'Song A'}],
    )

    class _WriteTrackingDB(_DB):
        def __getattr__(self, name):
            def record(*args, **kwargs):
                calls.append((name, args, kwargs))

            return record

    asyncio.run(
        preview_watch(_playlist(), _WriteTrackingDB(), downloader=None)
    )
    assert calls == []


def test_preview_of_an_artist_lists_new_releases(monkeypatch):
    albums = [
        {
            'album_id': 'al1',
            'name': 'First',
            'release_type': 'album',
        },
        {
            'album_id': 'al2',
            'name': 'Second',
            'release_type': 'single',
        },
    ]
    monkeypatch.setattr(
        monitor.providers,
        'artist_albums_from_channel_id',
        lambda _id: albums,
    )

    result = asyncio.run(
        preview_watch(_playlist(kind=monitor.KIND_ARTIST), _DB(), None)
    )

    assert result['kind'] == monitor.KIND_ARTIST
    assert [r['album_id'] for r in result['releases']] == ['al1', 'al2']


def test_preview_returns_nothing_when_the_fetch_fails(monkeypatch):
    def boom(_id):
        raise RuntimeError('spotify down')

    monkeypatch.setattr(monitor.providers, 'playlist_tracks_from_id', boom)
    result = asyncio.run(preview_watch(_playlist(), _DB(), None))
    assert result == {
        'kind': monitor.KIND_PLAYLIST,
        'tracks': [],
        'releases': [],
    }
