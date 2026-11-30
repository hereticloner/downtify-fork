"""FastAPI router for playlist Collections.

Kept as its own module so upstream merges into ``api.py`` never touch it.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from . import collections as coll
from . import spotify_context, stats_window
from . import stats as stats_mod
from .collection_actions import collection_analysis, collection_tracks
from .library_paths_cache import invalidate_library_paths_cache

router = APIRouter()


def _download_dir() -> Any:
    from main import DOWNLOAD_DIR  # noqa: PLC0415

    return DOWNLOAD_DIR


def _raise(exc: BaseException) -> None:
    status = getattr(exc, 'status_code', 400)
    raise HTTPException(status_code=status, detail=str(exc)) from exc


# ── The library snapshot smart rules are evaluated against ──────────
#
# Each helper is one piece of the snapshot the API layer already keeps
# warm (the playlist listing and the library metadata cache). They are
# plain functions so tests can swap them for a synthetic library.


def _library_context() -> Any:
    from downtify import api as api_mod  # noqa: PLC0415
    from main import DOWNLOAD_DIR  # noqa: PLC0415

    from .library_catalog import (  # noqa: PLC0415
        library_context_from_state,
    )

    return library_context_from_state(
        Path(DOWNLOAD_DIR),
        api_mod.state.settings,
        api_mod.state.track_index,
        metadata_cache=api_mod.state.metadata_cache,
        playlist_catalog=api_mod.state.playlist_catalog,
    )


def _list_playlists(ctx: Any) -> list[dict[str, Any]]:
    from .playlist_listing import list_library_playlists  # noqa: PLC0415

    return list_library_playlists(
        ctx.download_dir, ctx.slskd_dir, ctx.extra_dirs, stale_ok=True
    )


def _tracks_by_file(ctx: Any) -> dict[str, dict[str, Any]]:
    from .library_catalog import listing_for_request  # noqa: PLC0415

    return {
        str(entry.get('file') or ''): entry
        for entry in listing_for_request(ctx)
    }


def _play_counts() -> dict[str, int]:
    from downtify import api as api_mod  # noqa: PLC0415

    log = api_mod.state.activity
    if log is None:
        return {}
    counts: dict[str, int] = {}
    before = 0
    while True:
        page = log.entries(kinds=['playback'], limit=200, before=before)
        entries = page.get('entries') or []
        for entry in entries:
            detail = entry.get('detail') or {}
            track = detail.get('track') or {}
            name = str(track.get('file') or '').strip().replace('\\', '/')
            if name:
                counts[name] = counts.get(name, 0) + 1
        nxt = int(page.get('next') or 0)
        if not nxt or not entries:
            break
        before = nxt
    return counts


def _library_view() -> tuple[
    list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, int]
]:
    """The playlists, their tracks and per-file play counts, all at once."""

    ctx = _library_context()
    return _list_playlists(ctx), _tracks_by_file(ctx), _play_counts()


@router.get('/api/collections')
async def list_collections_endpoint() -> list[dict[str, Any]]:
    collections = coll.list_collections(_download_dir())
    # Only walk the library when a smart collection actually needs it; a
    # rule-less listing keeps its exact old shape.
    if not any(col.get('rules') for col in collections):
        return collections
    playlists, tracks, play_counts = _library_view()
    return [
        coll.resolve_collection(
            col,
            playlists=playlists,
            tracks=tracks,
            play_counts=play_counts,
        )
        for col in collections
    ]


@router.get('/api/collections/{name}')
async def get_collection_endpoint(name: str) -> dict[str, Any]:
    try:
        data = coll.get_collection(_download_dir(), name)
    except coll.CollectionError as exc:
        _raise(exc)
    if data.get('rules'):
        playlists, tracks, play_counts = _library_view()
        data = coll.resolve_collection(
            data,
            playlists=playlists,
            tracks=tracks,
            play_counts=play_counts,
        )
    data.setdefault('rules', [])
    return data


def _collection_action_view(
    name: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    data = coll.get_collection(_download_dir(), name)
    playlists, tracks, play_counts = _library_view()
    if data.get('rules'):
        data = coll.resolve_collection(
            data,
            playlists=playlists,
            tracks=tracks,
            play_counts=play_counts,
        )
    return data, playlists, tracks


@router.get('/api/collections/{name}/tracks')
def collection_tracks_endpoint(name: str) -> dict[str, Any]:
    try:
        data, playlists, tracks = _collection_action_view(name)
    except coll.CollectionError as exc:
        _raise(exc)
    return {'tracks': collection_tracks(data, playlists, tracks)}


@router.get('/api/collections/{name}/analysis')
def collection_analysis_endpoint(name: str) -> dict[str, Any]:
    try:
        data, playlists, tracks = _collection_action_view(name)
    except coll.CollectionError as exc:
        _raise(exc)
    return collection_analysis(data, playlists, tracks)


@router.post('/api/collections/{name}/rules')
async def set_collection_rules_endpoint(
    name: str, request: Request
) -> dict[str, Any]:
    payload = await request.json()
    try:
        return coll.set_rules(_download_dir(), name, payload.get('rules'))
    except (coll.CollectionError, coll.RuleError) as exc:
        _raise(exc)


@router.post('/api/collections/{name}/preview')
async def preview_collection_rules_endpoint(
    name: str, request: Request
) -> dict[str, Any]:
    payload = await request.json()
    try:
        data = coll.get_collection(_download_dir(), name)
        normalized = coll.normalize_rules(
            payload.get('rules') if isinstance(payload, dict) else None
        )
        draft = dict(data)
        if normalized:
            draft['rules'] = normalized
        else:
            draft.pop('rules', None)
        playlists, tracks, play_counts = _library_view()
        resolved = coll.resolve_collection(
            draft,
            playlists=playlists,
            tracks=tracks,
            play_counts=play_counts,
        )
    except (coll.CollectionError, coll.RuleError) as exc:
        _raise(exc)
    return {
        'name': resolved['name'],
        'playlists': resolved.get('playlists') or [],
        'computed': resolved.get('computed') or [],
    }


@router.get('/api/collections/{name}/cover')
def get_collection_cover_endpoint(name: str) -> FileResponse:
    try:
        data = coll.get_collection(_download_dir(), name)
    except coll.CollectionError as exc:
        _raise(exc)
    cover = data.get('cover')
    if not cover:
        raise HTTPException(status_code=404, detail='Cover not found')
    path = (
        Path(_download_dir())
        / 'Playlists'
        / coll.COLLECTIONS_DIR
        / 'covers'
        / cover
    )
    if not path.is_file():
        raise HTTPException(status_code=404, detail='Cover not found')
    return FileResponse(path, media_type='image/jpeg')


@router.put('/api/collections/{name}/cover')
async def put_collection_cover_endpoint(
    name: str, request: Request
) -> dict[str, Any]:
    content_type = request.headers.get('content-type', '').split(';', 1)[0]
    try:
        return coll.set_collection_cover(
            _download_dir(), name, await request.body(), content_type
        )
    except coll.CollectionError as exc:
        _raise(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.delete('/api/collections/{name}/cover')
def delete_collection_cover_endpoint(name: str) -> dict[str, Any]:
    try:
        return coll.remove_collection_cover(_download_dir(), name)
    except coll.CollectionError as exc:
        _raise(exc)


@router.post('/api/collections')
async def create_collection_endpoint(request: Request) -> dict[str, Any]:
    payload = await request.json()
    try:
        return coll.create_collection(
            _download_dir(), str(payload.get('name') or '')
        )
    except coll.CollectionError as exc:
        _raise(exc)


@router.post('/api/collections/{name}')
async def rename_collection_endpoint(
    name: str, request: Request
) -> dict[str, Any]:
    payload = await request.json()
    try:
        return coll.rename_collection(
            _download_dir(), name, str(payload.get('name') or '')
        )
    except coll.CollectionError as exc:
        _raise(exc)


@router.post('/api/collections/{name}/items')
async def edit_collection_items_endpoint(
    name: str, request: Request
) -> dict[str, Any]:
    payload = await request.json()
    add = payload.get('add') if isinstance(payload.get('add'), list) else []
    remove = (
        payload.get('remove')
        if isinstance(payload.get('remove'), list)
        else []
    )
    try:
        data = coll.add_to_collection(
            _download_dir(), name, [str(i) for i in add]
        )
        data = coll.remove_from_collection(
            _download_dir(), name, [str(i) for i in remove]
        )
        invalidate_library_paths_cache()
        return data
    except coll.CollectionError as exc:
        _raise(exc)


def _spotify_stats() -> dict[str, Any]:
    """The plays mirrored out of Spotify, for the Stats page.

    Read from the activity database the history import writes to (the
    same file the activity log uses - see ``main.py``). The import is
    opt-in, so an unreadable store, a missing module or a database that
    was never written is simply an empty panel, not an error.
    """

    from . import spotify_history  # noqa: PLC0415

    reader = getattr(spotify_history, 'get_recent_from_spotify', None)
    if reader is None:
        return {'recent': [], 'play_count': 0}
    from main import DATABASE_DIR  # noqa: PLC0415

    db_path = DATABASE_DIR / 'downtify_activity.db'
    try:
        recent = list(reader(db_path) or [])
        counter = getattr(spotify_history, 'count_plays', None)
        play_count = counter(db_path) if callable(counter) else 0
    except Exception:
        return {'recent': [], 'play_count': 0}
    return {'recent': recent, 'play_count': play_count}


@router.get('/api/stats')
async def stats_endpoint(
    request: Request,
    days: int = Query(30, ge=0, le=365),
    scope: str = Query('user'),
    selected_date: str | None = Query(None, alias='date'),
    pattern: str | None = Query(None),
    bucket: str | None = Query(None),
) -> dict[str, Any]:
    from downtify import api as api_mod  # noqa: PLC0415

    principal = api_mod.principal_of(request)
    if principal is None:
        raise HTTPException(status_code=401, detail='Sign in required')
    if scope not in {'user', 'server'}:
        raise HTTPException(status_code=400, detail='Unknown stats scope')
    if scope == 'server' and not principal.is_admin:
        raise HTTPException(status_code=403, detail='This needs an admin')
    if selected_date:
        try:
            parsed_date = date.fromisoformat(selected_date)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail='date must be YYYY-MM-DD'
            ) from exc
        if parsed_date.isoformat() != selected_date:
            raise HTTPException(
                status_code=400, detail='date must be YYYY-MM-DD'
            )
    pattern_kind: str | None = None
    pattern_bucket: int | None = None
    if bool(pattern) != bool(bucket):
        raise HTTPException(
            status_code=400,
            detail='pattern and bucket must be supplied together',
        )
    if pattern:
        if pattern not in {'hour', 'weekday'}:
            raise HTTPException(status_code=400, detail='Unknown pattern')
        try:
            pattern_bucket = int(bucket or '')
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail='bucket must be an integer'
            ) from exc
        maximum = 23 if pattern == 'hour' else 6
        if pattern_bucket < 0 or pattern_bucket > maximum:
            raise HTTPException(
                status_code=400, detail='bucket is out of range'
            )
        pattern_kind = pattern
    window = stats_window.resolve_stats_days(days)
    user_id = 0 if scope == 'server' else principal.user_id
    st = api_mod.state
    track_count = 0
    if st.track_index is not None:
        track_count = len(st.track_index.list_filenames())
    playlist_count = 0
    try:
        from main import DOWNLOAD_DIR  # noqa: PLC0415

        playlist_count = len([
            p
            for p in api_mod.list_library_playlists(
                DOWNLOAD_DIR, None, None, stale_ok=True
            )
        ])
    except Exception:
        playlist_count = 0
    likes = 0
    try:
        likes = st.likes.count() if st.likes is not None else 0
    except Exception:
        likes = 0
    activity = st.activity
    spotify = _spotify_stats()
    from main import DATABASE_DIR  # noqa: PLC0415

    activity_db = DATABASE_DIR / 'downtify_activity.db'
    measured = (
        st.playback.summary(user_id, days=window)
        if st.playback is not None
        else {
            'seconds': 0,
            'plays': 0,
            'completions': 0,
            'skips': 0,
            'completion_rate': 0.0,
            'skip_rate': 0.0,
        }
    )
    listening_stats = (
        st.listening.stats(user_id, days=window)
        if st.listening is not None
        else None
    )
    day_stats = (
        st.listening.day_plays(selected_date, user_id=user_id)
        if selected_date and st.listening is not None
        else None
    )
    pattern_stats = (
        st.listening.pattern_detail(
            user_id, window, pattern_kind, pattern_bucket
        )
        if pattern_kind
        and pattern_bucket is not None
        and st.listening is not None
        else None
    )
    if activity is None:
        return {
            'library': {'tracks': 0, 'playlists': 0, 'likes': 0},
            'downloads': {'total': 0, 'last_30_days': 0, 'per_day': []},
            'playback': {
                'total': 0,
                'measured': measured,
                'top_tracks': [],
                'heatmap': [],
                'streak_days': 0,
                'best_day': {'date': '', 'count': 0},
                'recent': [],
                'top_contexts': [],
                'profile': stats_mod.empty_listening_profile(),
                'period': {
                    'days': window,
                    'range': stats_window.stats_range_name(window),
                    'total': 0,
                    'by_source': {'downtify': 0, 'spotify': 0, 'lastfm': 0},
                },
                'unique': {'tracks': 0, 'artists': 0, 'albums': 0},
                'track_time': {
                    'seconds': 0,
                    'plays_with_duration': 0,
                    'plays_without_duration': 0,
                },
                'patterns': {'by_hour': [0] * 24, 'by_weekday': [0] * 7},
                'lastfm': {
                    'loved_plays': 0,
                    'mbid_plays': 0,
                    'imported_plays': 0,
                    'backfill': {
                        'done': False,
                        'oldest_at': '',
                        'newest_at': '',
                    },
                },
                'day': {'date': '', 'total': 0, 'plays': []},
                'pattern_detail': {
                    'kind': '',
                    'bucket': None,
                    'total': 0,
                    'by_source': {'downtify': 0, 'spotify': 0, 'lastfm': 0},
                    'top_tracks': [],
                    'top_artists': [],
                    'recent': [],
                    'truncated': False,
                },
                'context_labels': {},
            },
            'spotify': spotify,
        }
    data = stats_mod.build_stats(
        activity=activity,
        track_count=track_count,
        likes=likes,
        playlist_count=playlist_count,
        spotify_recent=spotify['recent'],
        spotify_play_count=spotify['play_count'],
        user_id=user_id,
        days=window,
        playback=st.playback,
        listening_stats=listening_stats,
        day_stats=day_stats,
        pattern_stats=pattern_stats,
    )
    contexts = [row.get('context') for row in data['playback']['top_contexts']]
    contexts.extend(row.get('context') for row in data['playback']['recent'])
    contexts.extend(
        row.get('context') for row in data['playback']['day']['plays']
    )
    contexts.extend(
        row.get('context')
        for row in data['playback']['pattern_detail']['recent']
    )
    data['playback']['context_labels'] = spotify_context.labels_for(
        activity_db, contexts
    )
    stats_mod.attach_cover_files(data, api_mod.library_context())
    return data


@router.delete('/api/collections/{name}')
async def delete_collection_endpoint(name: str) -> dict[str, Any]:
    try:
        return coll.delete_collection(_download_dir(), name)
    except coll.CollectionError as exc:
        _raise(exc)
