"""Playlist-as-album helpers (issue #531). Offline."""

from __future__ import annotations

from downtify.album_artist import (
    PLAYLIST_ALBUM,
    VARIOUS_ARTISTS,
    as_playlist_album,
)


def test_as_playlist_album_makes_one_compilation_in_playlist_order():
    songs = [
        {'name': 'Third', 'artists': ['AliasC'], 'downtify_track_order': 7},
        {
            'name': 'First',
            'artists': ['AliasA'],
            'album_name': 'Their Album',
            'album_artist': 'AliasA',
            'track_number': 4,
            'year': '2001',
            'downtify_track_order': 0,
        },
        {'name': 'Second', 'artists': ['AliasB'], 'downtify_track_order': 3},
    ]
    as_playlist_album(songs, 'Road Trip', 'https://img/playlist.jpg')

    by_name = {song['name']: song for song in songs}
    assert [
        by_name[n]['track_number'] for n in ('First', 'Second', 'Third')
    ] == [
        1,
        2,
        3,
    ]
    for song in songs:
        assert song['album_name'] == 'Road Trip'
        assert song['album_artist'] == VARIOUS_ARTISTS
        assert song['compilation'] is True
        assert song[PLAYLIST_ALBUM] is True
        assert song['album_track_total'] == 3
        assert song['cover_url'] == 'https://img/playlist.jpg'
    assert by_name['First']['artists'] == ['AliasA']
    assert by_name['First']['year'] == '2001'


def test_as_playlist_album_keeps_track_covers_without_a_playlist_cover():
    songs = [{'name': 'One', 'cover_url': 'https://img/one.jpg'}]
    as_playlist_album(songs, 'Road Trip')
    assert songs[0]['cover_url'] == 'https://img/one.jpg'
    assert songs[0]['track_number'] == 1


def test_as_playlist_album_needs_a_name():
    songs = [{'name': 'One'}]
    as_playlist_album(songs, '  ')
    assert songs == [{'name': 'One'}]
