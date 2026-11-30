"""Artwork for the Stats rows: the library knows the cover, the row may not."""

from __future__ import annotations

from downtify.library_catalog import cover_maps_from_entries
from downtify.stats import _cover_file, attach_cover_files

ENTRIES = [
    {
        'file': 'Hayko Cepkin/Paranoya/Paranoya.mp3',
        'title': 'Paranoya',
        'artist': 'Hayko Cepkin',
        'album': 'Paranoya',
        'album_artist': 'Hayko Cepkin',
        'has_cover': True,
    },
    {
        'file': 'Dylan Gers, Noah Yorke/Red Skies/Red Skies.mp3',
        'title': 'Red Skies',
        'artist': 'Dylan Gers, Noah Yorke',
        'album': 'Red Skies',
        'album_artist': 'Dylan Gers',
        'has_cover': True,
    },
    {
        'file': 'No Cover/No Cover.mp3',
        'title': 'No Cover',
        'artist': 'Nobody',
        'album': 'No Cover',
        'album_artist': 'Nobody',
        'has_cover': False,
    },
]


def test_track_key_resolves_a_row_without_an_album():
    tracks, _albums, _titles = cover_maps_from_entries(ENTRIES)
    row = {'artist': 'Hayko Cepkin', 'title': 'Paranoya', 'album': ''}

    assert (
        _cover_file(row, tracks, {}, {})
        == 'Hayko Cepkin/Paranoya/Paranoya.mp3'
    )


def test_album_artist_and_track_artist_both_resolve():
    tracks, albums, titles = cover_maps_from_entries(ENTRIES)
    row = {'artist': 'Dylan Gers', 'album': 'Red Skies'}

    assert albums[('dylan gers', 'red skies')] == (
        'Dylan Gers, Noah Yorke/Red Skies/Red Skies.mp3'
    )
    assert _cover_file(row, tracks, albums, titles) == (
        'Dylan Gers, Noah Yorke/Red Skies/Red Skies.mp3'
    )


def test_a_track_without_artwork_gets_no_cover():
    tracks, albums, titles = cover_maps_from_entries(ENTRIES)
    row = {'artist': 'Nobody', 'title': 'No Cover', 'album': 'No Cover'}

    assert not _cover_file(row, tracks, albums, titles)


def test_attach_cover_files_fills_every_stats_row(monkeypatch):
    maps = cover_maps_from_entries(ENTRIES)
    monkeypatch.setattr('downtify.stats.library_cover_maps', lambda ctx: maps)
    data = {
        'playback': {
            'top_tracks': [
                {'artist': 'Hayko Cepkin', 'title': 'Paranoya', 'album': ''}
            ],
            'recent': [
                {
                    'artist': 'Hayko Cepkin',
                    'title': 'Paranoya',
                    'album': '',
                }
            ],
            'period': {
                'top_tracks': [
                    {
                        'artist': 'Hayko Cepkin',
                        'title': 'Paranoya',
                        'album': '',
                    }
                ],
                'top_albums': [
                    {'artist': 'Hayko Cepkin', 'album': 'Paranoya'}
                ],
            },
            'profile': {'top_albums': []},
        }
    }

    attach_cover_files(data, None)

    rows = [
        data['playback']['top_tracks'][0],
        data['playback']['recent'][0],
        data['playback']['period']['top_tracks'][0],
        data['playback']['period']['top_albums'][0],
    ]
    for row in rows:
        assert row['cover_file'] == 'Hayko Cepkin/Paranoya/Paranoya.mp3'
