"""Album-artist helpers for playlist downloads."""

from __future__ import annotations

from typing import Any

VARIOUS_ARTISTS = 'Various Artists'

#: Song field marking a playlist downloaded as one album (issue #531): a
#: various-artists compilation titled after the playlist, whose tracks are
#: filed together under "Various Artists" instead of each under its own
#: first artist. See :func:`as_playlist_album`.
PLAYLIST_ALBUM = 'playlist_album'


def as_playlist_album(
    songs: list[dict[str, Any]], name: str, cover_url: str = ''
) -> None:
    """Make *songs*, a playlist's tracks, one album called *name*, in place.

    Each becomes a track of a various-artists compilation (album artist
    "Various Artists" and the compilation flag, which media servers like
    Plex and Navidrome group an album by), numbered in playlist order.
    *cover_url*, the playlist's own picture, becomes every track's cover,
    so the album has one. The tracks keep their own artists, titles and
    years.
    """

    album = str(name or '').strip()
    if not album:
        return
    positions = sorted(
        range(len(songs)),
        key=lambda i: (_track_order(songs[i], i), i),
    )
    for number, index in enumerate(positions, start=1):
        song = songs[index]
        song.update({
            'album_name': album,
            'album_artist': VARIOUS_ARTISTS,
            'compilation': True,
            PLAYLIST_ALBUM: True,
            'track_number': number,
            'album_track_total': len(songs),
        })
        if cover_url:
            song['cover_url'] = cover_url


def _track_order(song: dict[str, Any], index: int) -> int:
    try:
        return int(song.get('downtify_track_order'))
    except (TypeError, ValueError):
        return index
