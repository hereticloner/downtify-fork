"""Downtify entry point.

Boots the FastAPI app that powers the web UI. The previous incarnation
relied on the Spotify Web API (via ``spotdl`` + ``spotipy``); since that
path now requires a Spotify Premium account, this version resolves
metadata directly from the public ``open.spotify.com/embed`` endpoints
and pulls the audio from YouTube via ``yt-dlp``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import sqlite3
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.utils import is_body_allowed_for_status_code
from load_dotenv import load_dotenv
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware
from uvicorn import Config, Server

from downtify import (
    __version__,
    account_routes,
    api,
    auth_routes,
    backup,
    backup_schedule,
    download_failure_routes,
    download_policy_routes,
    lastfm_history,
    listening_history,
    mobile_routes,
    playback_routes,
    queue_schedule,
    spotify_context,
    spotify_history,
    spotify_sync,
    spotify_sync_api,
    stream_proxy,
    trash_routes,
)
from downtify.activity import ActivityLog
from downtify.auth import AuthMiddleware, AuthStore, auth_disabled_from_env
from downtify.backup_routes import router as backup_router
from downtify.cookies import CookiesStore
from downtify.cover_art import extract_cover_art
from downtify.cover_cache import CoverArtCache
from downtify.cover_thumbs import CoverThumbs
from downtify.cover_thumbs import normalize_size as normalize_cover_size
from downtify.discover import DiscoverStore
from downtify.discovery import Announcer, discovery_enabled
from downtify.download_failures import DownloadFailureStore
from downtify.download_queue import PendingDownloads
from downtify.downloader import Downloader
from downtify.errors import code_for
from downtify.external_sync import ExternalSyncJob
from downtify.file_providers import FileProviders
from downtify.library_archive import (
    MAX_ARCHIVE_FILES,
    ArchiveTicketStore,
    archive_filename,
    stream_library_zip,
)
from downtify.library_catalog import (
    TRACK_QUERY_LIMIT_MAX,
    filter_library_entries,
    list_entries_for_stored_paths,
    list_library_entries,
    list_library_paths,
    listing_for_request,
    resolve_library_file,
    resolve_library_image,
)
from downtify.library_cleanup import remove_track_leftovers
from downtify.library_metadata_cache import LibraryMetadataCache
from downtify.library_paths import library_file_root
from downtify.library_paths_cache import (
    bind_listing_store,
    set_listing_refresh_fn,
    set_listing_refresh_gate,
)
from downtify.library_sync import LibrarySync
from downtify.library_trash import trash_from_env
from downtify.library_upgrade import LibraryUpgradeRunner, UpgradeDeps
from downtify.library_upgrade_db import LibraryUpgradeDB
from downtify.likes import LikedTracks
from downtify.listening_history import ListeningStore
from downtify.lyrics import read_track_lyrics
from downtify.lyrics_cache import LyricsLookupCache
from downtify.monitor import PlaylistMonitorDB, monitor_loop, reconcile_loop
from downtify.navidrome_index import NavidromeIndex
from downtify.playback import PlaybackStore
from downtify.playlist_batches import PlaylistBatchStore, ensure_batch_records
from downtify.playlist_catalog import PlaylistCatalog
from downtify.playlist_listing import list_library_playlists
from downtify.playlist_spotify_cache import (
    PlaylistSpotifyCache,
    playlist_spotify_cache_loop,
)
from downtify.security_headers import SecurityHeadersMiddleware
from downtify.server_identity import ServerIdentity
from downtify.server_port import (
    DEFAULT_PORT,
    resolve_port,
    restart_wanted,
    set_restart_handler,
    write_runtime_port,
)
from downtify.stream import stream_cache_from_env
from downtify.telegram_commands import TelegramCommandBot
from downtify.telemetry import redact_url_secrets
from downtify.track_index import TrackIndex
from downtify.traffic import TrafficCounters, traffic_flush_loop
from downtify.transcode import transcoder_from_env
from downtify.update_check import UpdateChecker, update_check_loop

load_dotenv()


class _Server(Server):
    """Close tracked WebSockets before uvicorn waits on open connections.

    Uvicorn's shutdown order is: stop accepting, ask connections to
    close, *wait* for them, then run lifespan. The SPA keeps a
    WebSocket plus HTTP keep-alive (queue poll). Waiting on those is
    why the first Ctrl+C still served requests until a second press
    set ``force_exit``.
    """

    async def shutdown(self, sockets=None):
        try:
            await api.state.connections.close_all()
        except Exception:
            logger.exception('Could not close WebSockets on shutdown')
        await super().shutdown(sockets)


class _InterceptHandler(logging.Handler):
    """Redirect all stdlib logging records into loguru."""

    @staticmethod
    def emit(record: logging.LogRecord) -> None:
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = sys._getframe(6), 6
        while frame and frame.f_code.co_filename == logging.__file__:
            frame = frame.f_back  # type: ignore[assignment]
            depth += 1
        # Request lines (uvicorn.access) may carry a signed URL's
        # signature or a WebSocket ticket.
        logger.opt(depth=depth, exception=record.exc_info).log(
            level, redact_url_secrets(record.getMessage())
        )


def _setup_logging(level: str) -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        format=(
            '<green>{time:YYYY-MM-DD HH:mm:ss}</green> | '
            '<level>{level: <8}</level> | '
            '<cyan>{name}</cyan> - '
            '<level>{message}</level>'
        ),
        level=level.upper(),
        colorize=None,
    )
    logging.basicConfig(handlers=[_InterceptHandler()], level=0, force=True)
    # Explicitly override uvicorn's loggers before it starts — uvicorn will
    # still write to these logger names, and we want them flowing through
    # loguru rather than being printed raw by uvicorn's default handler.
    for _name in ('uvicorn', 'uvicorn.error', 'uvicorn.access', 'fastapi'):
        _log = logging.getLogger(_name)
        _log.handlers = [_InterceptHandler()]
        _log.propagate = False


DOWNLOAD_DIR = Path(os.getenv('DOWNLOAD_DIR', '/downloads'))
DATABASE_DIR = Path(os.getenv('DATABASE_DIR', '/data'))
WEB_GUI_LOCATION = os.getenv('WEB_GUI_LOCATION', '/downtify/frontend/dist')
DEFAULT_HOST = os.getenv('HOST', '0.0.0.0')
# Where the server listens, for the LAN announcement; set by main().
_LISTEN: dict[str, Any] = {
    'host': DEFAULT_HOST,
    'port': DEFAULT_PORT,
    'source': 'default',
}


class SPAStaticFiles(StaticFiles):
    """Serve ``index.html`` for unknown paths so SPA routing works."""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except Exception:
            return await super().get_response('index.html', scope)


def _fix_mime_types() -> None:
    mimetypes.add_type('application/javascript', '.js')
    mimetypes.add_type('application/javascript', '.mjs')
    mimetypes.add_type('text/css', '.css')


def _extract_cover(path: Path) -> tuple[bytes | None, str | None]:
    """Return ``(image_bytes, mime)`` for a track's cover, or ``(None, None)``.

    Embedded art first (ID3 APIC, FLAC Picture, MP4 ``covr``, Vorbis
    METADATA_BLOCK_PICTURE), then a ``cover.jpg``/``folder.jpg`` next to
    the file. The reader lives in ``downtify/cover_art.py`` so the library
    catalog's ``has_cover`` flag and the cover cache use the same logic.
    """

    return extract_cover_art(path)


def _cover_size(value: str) -> int:
    """The cover size (px, longest side) a ``?size=`` query asks for.

    ``150``, ``300`` and ``600`` are the sizes made; a smaller request
    rounds up to the next one, anything bigger is the full picture
    (``0``). A value that is not a size at all is a bad request.
    """

    wanted = str(value or '').strip()
    if not wanted or wanted == 'full':
        return 0
    try:
        int(wanted)
    except ValueError:
        raise HTTPException(
            status_code=400, detail='Invalid cover size'
        ) from None
    return normalize_cover_size(wanted)


#: Hard cap on a single batch-delete request, so an accidental
#: "select everything" on a huge library can't tie up a request
#: forever or send a payload that's obviously not a real selection.
MAX_BATCH_DELETE = 2000

#: Prepared "download these tracks as a ZIP" selections, claimed by the
#: browser navigation that follows (see downtify/library_archive.py).
_ARCHIVE_TICKETS = ArchiveTicketStore()


def _library_root_for(
    file: str,
    base: Path,
    slskd_dir: Optional[Path],
    extra_dirs: tuple[Path, ...] = (),
) -> tuple[Path, str]:
    """``(root, path relative to root)`` for a library path.

    ``slskd/...`` paths are slskd downloads left in place under the slskd
    folder; ``ext/<id>/...`` paths are extra library folders. Everything
    else is relative to the downloads folder.
    """
    return library_file_root(file, base, slskd_dir, extra_dirs)


def _delete_track_file(
    file: str,
    base: Path,
    slskd_dir: Optional[Path] = None,
    extra_dirs: tuple[Path, ...] = (),
) -> dict:
    """Delete one track (``file``, relative to ``base``) plus its
    sidecars, and prune the folder it leaves behind if it's now empty.

    ``slskd/...`` paths are resolved against ``slskd_dir`` instead, with the
    same cleanup, and pruning stops at the slskd folder. Extra-folder
    tracks (``ext/<id>/...``) resolve against ``extra_dirs``.

    Returns ``{'deleted': True}`` or ``{'deleted': False, 'error': str}``
    — this is the exact shape ``DELETE /delete`` has always returned;
    ``DELETE /delete/batch`` reuses it per file.
    """
    root, relative = _library_root_for(file, base, slskd_dir, extra_dirs)
    # Resolve and confine to its root to prevent path traversal.
    try:
        full = (root / relative).resolve()
        full.relative_to(root)
    except (ValueError, RuntimeError):
        return {'deleted': False, 'error': 'Invalid path'}
    if not full.is_file():
        return {'deleted': False, 'error': 'File not found'}
    try:
        full.unlink()
    except Exception as exc:
        return {'deleted': False, 'error': str(exc)}
    remove_track_leftovers(full, root)
    return {'deleted': True}


def _delete_tracks_batch(
    files: list[str],
    base: Path,
    slskd_dir: Optional[Path] = None,
    extra_dirs: tuple[Path, ...] = (),
) -> dict:
    """Delete every file in ``files`` (each relative to ``base``).

    Each file is handled independently through :func:`_delete_track_file`
    — one bad path or an already-gone file doesn't stop the rest.
    Raises :class:`ValueError` if ``files`` is larger than
    :data:`MAX_BATCH_DELETE`, so an accidental "select everything" on a
    huge library can't tie up a request forever.
    """
    # Dedupe (order-preserving) so a client sending the same path twice
    # can't have the second attempt report a spurious "File not found"
    # for a file the first attempt already removed.
    files = list(dict.fromkeys(files))
    if len(files) > MAX_BATCH_DELETE:
        raise ValueError(
            f'Cannot delete more than {MAX_BATCH_DELETE} files in one request'
        )
    results = {
        f: _delete_track_file(f, base, slskd_dir, extra_dirs) for f in files
    }
    deleted = sum(1 for r in results.values() if r['deleted'])
    return {
        'deleted_count': deleted,
        'failed_count': len(files) - deleted,
        'results': results,
    }


def _spotify_id_for_library_file(stored_path: str) -> str:
    """The Spotify track a library file was downloaded for, if known."""

    index = api.state.track_index
    if index is None:
        return ''
    return index.spotify_id_for_filename(stored_path) or ''


def _downloads_using_disk() -> bool:
    """True while a queue job is writing audio (yt-dlp / ffmpeg)."""

    return any(
        str(job.get('status') or '') in {'queued', 'downloading'}
        for job in api.state.download_jobs.values()
    )


def _warm_library_listing() -> None:
    """Build ``GET /tracks`` in the background so the first UI load is warm."""

    try:
        ctx = api.library_context()
        set_listing_refresh_fn(lambda: list_library_entries(ctx))
        list_library_entries(ctx)
    except Exception:
        logger.opt(exception=True).debug('Library listing warm failed')


# The monitor-history import runs once per monitor DB state; the marker
# records which state was imported. Bump the version to force one more
# import (see :func:`_backfill_done`).
_BACKFILL_MARKER = DATABASE_DIR / 'downtify_backfill.json'
_BACKFILL_VERSION = 1


def _backfill_signature(monitor_db_path: Path) -> str:
    """What the history import covers: the downloaded-track rows.

    The monitor writes ``last_checked`` into its database on every check, so
    its mtime says nothing about new tracks - only these rows do. Added or
    removed tracks change the signature and the import runs again.
    """

    path = Path(monitor_db_path)
    if not path.is_file():
        return ''
    digest = hashlib.sha1()
    count = 0
    last_id = 0
    try:
        with sqlite3.connect(str(path)) as conn:
            for row_id, filename in conn.execute(
                'SELECT id, filename FROM downloaded_tracks ORDER BY id'
            ):
                count += 1
                last_id = int(row_id or 0)
                digest.update(f'{row_id}:{filename or 0}\n'.encode())
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return ''
    return f'{count}:{last_id}:{digest.hexdigest()[:12]}'


def _backfill_done(monitor_db_path: Path) -> bool:
    """True when this monitor history was already imported into /data.

    The import used to run on every start, re-scanning every track in the
    monitor history - one SQLite connection per row - which took minutes
    on a library of a few hundred rows. The signature covers the downloaded
    tracks the import reads, so a start that finds nothing new skips it.
    """

    signature = _backfill_signature(monitor_db_path)
    if not signature:
        return False
    # The import fills the stores in /data/downtify_library.db: with that file
    # gone (a wiped or replaced volume) the marker says nothing about them.
    if not (DATABASE_DIR / 'downtify_library.db').is_file():
        return False
    try:
        data = json.loads(_BACKFILL_MARKER.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    return (
        str(data.get('monitor_db') or '') == signature
        and int(data.get('version') or 0) == _BACKFILL_VERSION
    )


def _mark_backfill_done(monitor_db_path: Path) -> None:
    signature = _backfill_signature(monitor_db_path)
    if not signature:
        return
    try:
        _BACKFILL_MARKER.write_text(
            json.dumps({
                'version': _BACKFILL_VERSION,
                'monitor_db': signature,
            }),
            encoding='utf-8',
        )
    except OSError:
        logger.debug('Could not write the library backfill marker')


def _open_library_stores(monitor_db_path: Path) -> bool:
    """Open the library catalog/index/cache stores in /data and import the
    Playlist Monitor history into the track index.

    Returns whether the playlist catalog still needs the same import. That
    half walks every history row and stats a file per row, so it runs after
    startup instead (see :func:`_deferred_backfill`).
    """

    library_db = DATABASE_DIR / 'downtify_library.db'
    api.state.track_index = TrackIndex(library_db)
    api.state.navidrome_index = NavidromeIndex(library_db)
    api.state.metadata_cache = LibraryMetadataCache(library_db)
    bind_listing_store(library_db)
    set_listing_refresh_gate(_downloads_using_disk)
    api.state.playlist_catalog = PlaylistCatalog(library_db)
    api.state.file_providers = FileProviders(library_db)
    api.state.pending_downloads = PendingDownloads(library_db)
    api.state.download_failures = DownloadFailureStore(library_db)
    api.state.playlist_batch_store = PlaylistBatchStore(library_db)
    api.state.playlist_spotify_cache = PlaylistSpotifyCache(library_db)
    api.state.playlist_sync_store = spotify_sync.SyncSnapshotStore(
        DATABASE_DIR / 'downtify_spotify_sync.json'
    )
    api.state.lyrics_cache = LyricsLookupCache(library_db)
    api.state.likes = LikedTracks(library_db)
    # Per-user byte counters (downtify/traffic.py): what the server
    # fetched upstream, per account.
    api.state.traffic = TrafficCounters(library_db)
    # The music trash (downtify/library_trash.py), when the operator
    # turned it on. A configuration that doesn't load stops the server:
    # carrying on would quietly bring permanent deletion back.
    try:
        api.state.library_trash = trash_from_env(DOWNLOAD_DIR, library_db)
    except (OSError, ValueError, KeyError, TypeError) as error:
        logger.error(
            'Music trash configuration unusable ({}): fix '
            'DOWNTIFY_TRASH_CONFIG or unset it',
            error,
        )
        raise
    if api.state.library_trash is not None:
        logger.info(
            'Music trash on ({} worker): {}',
            api.state.library_trash.worker,
            ', '.join(sorted(api.state.library_trash.roots)),
        )
    if api.state.downloader is not None:
        api.state.downloader.trash_store = api.state.library_trash
    # The mobile API (downtify/mobile_routes.py).
    api.state.library_sync = LibrarySync(library_db)
    api.state.transcoder = transcoder_from_env(DATABASE_DIR)
    # The on-disk cache of streamed audio (downtify/stream.py): what
    # GET /api/stream/file serves.
    api.state.stream_cache = stream_cache_from_env(DATABASE_DIR)
    # Resolved direct URLs for GET /api/stream/proxy (see
    # downtify/stream_proxy.py): cached so a repeat play skips yt-dlp.
    api.state.stream_urls = stream_proxy.DirectUrlCache()
    api.state.cover_thumbs = CoverThumbs(DATABASE_DIR / 'cover_thumbs')
    api.state.discover = DiscoverStore(library_db)
    api.state.cover_cache = CoverArtCache(DATABASE_DIR / 'cover_cache')
    api.state.upgrade_runner = LibraryUpgradeRunner(
        LibraryUpgradeDB(library_db),
        UpgradeDeps(
            context=api.library_context,
            settings=lambda: api.state.settings,
            version=api.state.version,
            spotify_id_for=_spotify_id_for_library_file,
            lyrics_cache=api.state.lyrics_cache,
            publish=api.broadcast_upgrade_progress,
        ),
    )
    api.state.external_sync = ExternalSyncJob(
        DATABASE_DIR / 'external_sync.json'
    )
    if _backfill_done(monitor_db_path):
        logger.debug(
            'Library backfill: monitor history unchanged, nothing imported'
        )
        return False
    started = time.perf_counter()
    try:
        imported = api.state.track_index.backfill_from_monitor_db(
            monitor_db_path
        )
        logger.info(
            'Track library index: imported {} path(s) from monitor '
            'history in {:.1f}s',
            imported,
            time.perf_counter() - started,
        )
    except Exception:
        logger.exception('Track library backfill from monitor db failed')
    return True


async def _deferred_backfill(
    monitor_db_path: Path, *, catalog_import: bool
) -> None:
    """Run the rest of the monitor-history import off the event loop.

    :func:`_backfill_library_history` is blocking work, so it goes to a
    thread: the server keeps answering requests while the catalog fills in.
    """

    await asyncio.to_thread(
        _backfill_library_history, monitor_db_path, catalog_import
    )


def _backfill_library_history(
    monitor_db_path: Path, *, catalog_import: bool
) -> None:
    """Link the playlist catalog (and its batch rows) to the monitor history.

    Blocking: every history row costs a few syscalls on the library volume,
    which kept the server from answering for minutes when this ran before
    the first request. The playlist list starts empty and fills in a few
    seconds after startup.

    *catalog_import* is False when this history was already imported
    (:func:`_backfill_done`); the batch rows are registered either way, since
    a playlist can reach the catalog without the history changing.
    """

    overall = time.perf_counter()
    if catalog_import:
        ctx = api.library_context()
        started = time.perf_counter()
        linked = 0
        try:
            linked = api.state.playlist_catalog.backfill_from_monitor_db(
                monitor_db_path,
                download_dir=ctx.download_dir,
                slskd_dir=ctx.slskd_dir,
            )
        except Exception:
            logger.exception(
                'Playlist catalog backfill from monitor db failed'
            )
        logger.info(
            'Playlist catalog: linked {} track(s) from monitor history '
            'in {:.1f}s',
            linked,
            time.perf_counter() - started,
        )
        _mark_backfill_done(monitor_db_path)
    try:
        registered = ensure_batch_records(
            api.state.playlist_batch_store,
            api.collect_playlist_batch_sync_rows(),
        )
    except Exception:
        logger.exception('Playlist batch sync from library failed')
    else:
        if registered:
            logger.info(
                'Playlist batches: registered {} playlist(s) from library',
                registered,
            )
    logger.info(
        'Library backfill: done in {:.1f}s',
        time.perf_counter() - overall,
    )


def open_auth_store() -> AuthStore:
    """The sign-in store in /data (``downtify_auth.db``, ``.auth_secret``).

    The first start creates the admin ``admin`` / ``downtify``; on a
    server that ran an older version before (its files are in /data),
    the web app also tells whoever signs in next that accounts exist now.
    """

    DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    existing = any(
        (DATABASE_DIR / name).exists()
        for name in (
            'settings.json',
            'downtify_monitor.db',
            'downtify_auth.db',
        )
    )
    if os.getenv('DOWNTIFY_REQUIRE_SIGN_IN', '').strip():
        logger.warning(
            'DOWNTIFY_REQUIRE_SIGN_IN is no longer used: signing in is '
            'always required. Remove it from your configuration.'
        )
    disabled = auth_disabled_from_env()
    if disabled:
        logger.warning(
            'DOWNTIFY_DISABLE_AUTH is on: no sign-in, anyone who can reach '
            'this server uses it as the admin. Only for a server nobody '
            'else can reach.'
        )
    return AuthStore(
        DATABASE_DIR / 'downtify_auth.db',
        DATABASE_DIR / '.auth_secret',
        existing_install=existing,
        auth_disabled=disabled,
    )


def build_app() -> FastAPI:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    DATABASE_DIR.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        api.state.loop = loop
        api.state.download_semaphore = asyncio.Semaphore(
            api._clamp_parallel_downloads(
                api.state.settings.get('max_parallel_downloads', 3)
            )
        )
        db_path = DATABASE_DIR / 'downtify_monitor.db'
        api.state.monitor_db = PlaylistMonitorDB(db_path)
        api.state.downloader.download_policy = (
            api.state.monitor_db.download_policy
        )
        api.state.downloader.download_policy_limit = lambda: (
            api.state.settings.get('download_retry_budget_minutes', 0)
        )
        backfill_pending = _open_library_stores(db_path)
        threading.Thread(
            target=_warm_library_listing,
            name='downtify-library-warm',
            daemon=True,
        ).start()
        # Keeps the cached Spotify track lists of known playlists fresh for
        # the playlist batch reports.
        api.spawn_task(
            playlist_spotify_cache_loop(
                api.state.playlist_spotify_cache,
                api.known_spotify_playlist_ids,
            ),
            name='playlist-spotify-cache',
        )
        # Counted bytes are held in memory (an event-loop write per
        # response stalled every request); this saves them.
        api.spawn_task(
            traffic_flush_loop(lambda: api.state.traffic),
            name='traffic-flush',
        )
        # Keeps downloaded Spotify playlists in step with their Spotify
        # source (see downtify/spotify_sync.py). Off by default; the loop
        # idles whenever the switch is off.
        api.spawn_task(
            spotify_sync.spotify_sync_loop(
                get_settings=lambda: api.state.settings,
                get_playlists=spotify_sync_api.sync_playlists,
                get_credentials=spotify_sync_api.sync_credentials,
                get_store=lambda: api.state.playlist_sync_store,
                apply=spotify_sync_api.apply_sync_diff,
                broadcast=api.state.connections.broadcast,
            ),
            name='spotify-sync-loop',
        )
        # Catch the newest provider page immediately, but do not await it:
        # reconciliation/enrichment can grow with history and must never
        # hold the ASGI lifespan (and port 8000) open.

        async def catch_up_history() -> None:
            try:
                summary = await listening_history.catch_up_listening_history(
                    api.state.settings,
                    DATABASE_DIR / 'downtify_activity.db',
                    api.state.listening,
                    user_id=int(
                        (api.state.auth.users.first_admin() or {}).get('id')
                        or 0
                    ),
                    persist_tokens=api._persist_mirror_tokens,
                )
                logger.info('Listening history catch-up: {}', summary)
            except Exception:
                logger.exception('Listening history catch-up failed')

        api.spawn_task(catch_up_history(), name='listening-history-catchup')
        # Reads the account's Spotify listening history back into its own
        # table (see downtify/spotify_history.py). It rides the same
        # OAuth connection and is off by default; the loop idles (and
        # never calls Spotify) until the user turns import on.
        api.spawn_task(
            spotify_history.spotify_history_loop(
                cfg_getter=lambda: api.state.settings,
                db_path=DATABASE_DIR / 'downtify_activity.db',
                persist_tokens=api._persist_mirror_tokens,
                listening_getter=lambda: api.state.listening,
                user_id_getter=lambda: int(
                    (api.state.auth.users.first_admin() or {}).get('id') or 0
                ),
            ),
            name='spotify-history-loop',
        )
        api.spawn_task(
            spotify_context.spotify_context_loop(
                cfg_getter=lambda: api.state.settings,
                db_path=DATABASE_DIR / 'downtify_activity.db',
                persist_tokens=api._persist_mirror_tokens,
            ),
            name='spotify-context-loop',
        )
        # Drain historical provider rows after the server is listening so a
        # large first import cannot hold startup or health checks open.
        api.spawn_task(
            listening_history.bootstrap_listening_history(
                api.state.activity,
                DATABASE_DIR / 'downtify_activity.db',
                api.state.listening,
                user_id=int(
                    (api.state.auth.users.first_admin() or {}).get('id') or 0
                ),
            ),
            name='listening-history-bootstrap',
        )
        # Imports the connected Last.fm account's scrobbles, newest first
        # and then backwards in bounded pages. Off by default; the loop
        # idles until scrobbling.import_history is enabled.
        api.spawn_task(
            lastfm_history.lastfm_history_loop(
                cfg_getter=lambda: api.state.settings,
                db_path=DATABASE_DIR / 'downtify_activity.db',
                listening_getter=lambda: getattr(api.state, 'listening', None),
                user_id_getter=lambda: int(
                    (api.state.auth.users.first_admin() or {}).get('id') or 0
                ),
            ),
            name='lastfm-history-loop',
        )
        # Hourly check against GitHub Releases (see
        # downtify/update_check.py) so the footer can tell the user a
        # newer Downtify is out. GET /api/check_update only ever reads
        # this loop's cached result — the request to GitHub never blocks
        # a page load.
        api.state.update_checker = UpdateChecker()
        api.spawn_task(
            update_check_loop(api.state.update_checker),
            name='update-check-loop',
        )
        # "Found on this network" in the apps (downtify/discovery.py).
        if discovery_enabled() and api.state.identity is not None:
            announcer = Announcer(
                api.state.identity,
                version=__version__,
                port=_LISTEN['port'],
                host=_LISTEN['host'],
            )
            if await announcer.start():
                api.state.discovery = announcer
        # The liked songs playlist is a file; if it was deleted (or the
        # library moved) while Downtify was off, write it again.
        try:
            api._sync_liked_playlist()
        except Exception:
            logger.exception('Liked songs playlist: could not sync')
        # A library upgrade can run for hours, so a restart in the
        # middle of one picks the queue back up where it stopped.
        if api.state.upgrade_runner is not None:
            try:
                api.state.upgrade_runner.resume_after_restart()
            except Exception:
                logger.exception('Library upgrade: could not resume')
        # Apply the time window before restoring jobs so a quiet period
        # never starts downloads during startup.
        queue_schedule.QueueSchedule(
            lambda: api.state.settings, api.queue_pause.set_quiet
        ).apply()
        # The download queue (and its pause switch) outlives a restart
        # or an update: unfinished jobs are queued again.
        try:
            await api.restore_download_queue()
        except Exception:
            logger.exception('Download queue: could not restore')

        telegram_bot = TelegramCommandBot(
            token='',
            admin_chat_id='',
            settings_provider=lambda: api.state.settings,
            secrets_provider=api.state.notification_store.load,
            status_provider=lambda: {
                'version': api.state.version,
                'queue': api.get_queue_state(),
            },
            queue_provider=api.get_queue,
        )
        api.spawn_task(telegram_bot.run(), name='telegram-command-bot')
        api.spawn_task(
            backup_schedule.backup_schedule_loop(), name='backup-schedule-loop'
        )
        api.spawn_task(
            queue_schedule.schedule_loop(
                lambda: api.state.settings,
                api.queue_pause.set_quiet,
                on_change=lambda _active: api._broadcast_queue_state(),
            ),
            name='queue-schedule-loop',
        )

        # Start filesystem/playlist sweeps only after startup-critical work
        # is done. An overdue watch can occupy the default executor for a
        # long time; starting it earlier can starve provider catch-up and
        # prevent the ASGI lifespan from completing at all.
        api.spawn_task(
            monitor_loop(
                db=api.state.monitor_db,
                get_downloader=lambda: api.state.downloader,
                broadcast=api.state.connections.broadcast,
                loop=loop,
                settings=api.state.settings,
                get_library=api.library_stores,
                notify=api.notify_event,
            ),
            name='monitor-loop',
        )
        # Separate hourly sweep that forgets a downloaded-track record once
        # its file is gone from the downloads directory — see
        # downtify/monitor.py:reconcile_loop for why this is a distinct,
        # slower cadence from the per-watch monitor_loop above.
        api.spawn_task(
            reconcile_loop(
                db=api.state.monitor_db,
                get_downloader=lambda: api.state.downloader,
            ),
            name='reconcile-loop',
        )

        yield

        # The playlist half of the monitor-history import used to run before
        # the first request could be served, which held up startup for
        # minutes on a large library. It starts here, after ``yield``, and
        # runs in a thread: the playlist list is empty for the first few
        # seconds and fills in once the import lands.
        api.spawn_task(
            _deferred_backfill(db_path, catalog_import=backfill_pending),
            name='library-backfill',
        )

        if api.state.discovery is not None:
            await api.state.discovery.stop()
            api.state.discovery = None
        await api.shutdown_resources()

    app = FastAPI(
        lifespan=lifespan,
        title='Downtify',
        description=(
            'Download your Spotify playlists and songs along with album '
            'art and metadata in a self-hosted way via Docker.'
        ),
        version=__version__,
    )

    # Every HTTP error goes out as ``{"detail": ..., "code": ...}`` - the
    # human text plus a stable machine code the web UI translates
    # (downtify/errors.py). ``detail`` keeps its old string value, so API
    # clients that read it are unaffected.
    @app.exception_handler(StarletteHTTPException)
    async def _coded_http_error(
        request: Request, exc: StarletteHTTPException
    ) -> Response:
        headers = getattr(exc, 'headers', None)
        if not is_body_allowed_for_status_code(exc.status_code):
            return Response(status_code=exc.status_code, headers=headers)
        return JSONResponse(
            status_code=exc.status_code,
            content={'detail': exc.detail, 'code': code_for(exc)},
            headers=headers,
        )

    # FastAPI's own body validation errors are not ``HTTPException``s;
    # give them a code too (the ``detail`` list is left as is).
    @app.exception_handler(RequestValidationError)
    async def _coded_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                'detail': jsonable_encoder(exc.errors()),
                'code': 'request.invalid',
            },
        )

    # Sign-in and paired apps (downtify/auth.py). Added before CORS so
    # CORS stays outermost and answers preflights without credentials.
    api.state.identity = ServerIdentity(DATABASE_DIR)
    # Where this server listens (downtify/server_port.py), for Settings.
    api.state.listen = _LISTEN
    api.state.auth = open_auth_store()
    activity_db = DATABASE_DIR / 'downtify_activity.db'
    api.state.activity = ActivityLog(activity_db)
    api.state.playback = PlaybackStore(activity_db)
    api.state.listening = ListeningStore(activity_db)
    admin = api.state.auth.users.first_admin()
    history_user_id = int((admin or {}).get('id') or 0)
    spotify_history.ensure_schema(activity_db, user_id=history_user_id)
    spotify_context.ensure_schema(activity_db)
    app.add_middleware(
        AuthMiddleware,
        get_store=lambda: api.state.auth,
        get_tickets=lambda: api.state.ws_tickets,
    )
    # No credentials across origins: the web app is served from this same
    # origin, and apps send a token header. Allowing credentials with a
    # wildcard origin would let any website use a signed-in browser.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=['*'],
        allow_credentials=False,
        allow_methods=['*'],
        allow_headers=['*'],
        # What a Cast receiver (or any player on another origin) reading
        # a signed stream URL needs to see to seek.
        expose_headers=[
            'Accept-Ranges',
            'Content-Length',
            'Content-Range',
            'ETag',
            'X-Downtify-Transcoded',
        ],
    )
    # Compress large JSON listings (``GET /tracks``) for the web UI.
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    # Outermost: every response leaves with the baseline headers, including
    # the auth middleware's own 401s and the media routes.
    app.add_middleware(SecurityHeadersMiddleware)

    settings_path = DATABASE_DIR / 'settings.json'
    api.state.settings_path = settings_path
    api.state.notification_store = api.notifications.NotificationStore(
        DATABASE_DIR / 'notifications.json'
    )
    api.state.backup_store = backup.BackupStore(DATABASE_DIR)
    api.state.settings = api._load_settings(settings_path)

    # Lives alongside settings.json in the /data volume so an uploaded
    # cookies.txt survives container updates.
    cookies_store = CookiesStore(DATABASE_DIR / 'cookies.txt')
    api.state.cookies_store = cookies_store

    api.state.version = __version__
    api.state.downloader = Downloader(
        DOWNLOAD_DIR,
        cookies_store=cookies_store,
        audio_format=api.state.settings['format'],
        audio_bitrate=api.state.settings.get('bitrate', '320'),
        output_template=api.state.settings['output'].replace(
            '.{output-ext}', ''
        ),
        lyrics_providers=api._effective_lyrics_providers(api.state.settings),
        lyrics_synced_only=bool(
            api.state.settings.get('lyrics_synced_only', False)
        ),
        lyrics_cache=api.state.lyrics_cache,
        organize_by_artist=bool(
            api.state.settings.get('organize_by_artist', False)
        ),
        organize_by_album=bool(
            api.state.settings.get('organize_by_album', False)
        ),
        download_cover_art=bool(
            api.state.settings.get('download_cover_art', True)
        ),
        overwrite_existing_files=bool(
            api.state.settings.get('overwrite_existing_files', True)
        ),
        write_replaygain=bool(
            api.state.settings.get('write_replaygain', False)
        ),
        audio_providers=api._effective_audio_providers(api.state.settings),
    )
    yt_clients = api.state.settings.get('yt_player_clients') or []
    yt_tokens = api.state.settings.get('yt_po_tokens') or []
    api.state.downloader.yt_player_clients = [
        c.strip() for c in yt_clients if c.strip()
    ] or None
    api.state.downloader.yt_po_tokens = [
        t.strip() for t in yt_tokens if t.strip()
    ] or None
    api.normalize_lyrics_location(api.state.settings)
    api.bind_lrc_resolver()
    # A finished download (from the UI or a monitor sweep alike) records
    # which provider fetched it and seeds its artist's profile.
    api.state.downloader.on_downloaded = api.after_download
    api.providers.set_cover_resolution(
        api._clamp_cover_resolution(
            api.state.settings.get(
                'cover_resolution', api.providers.DEFAULT_COVER_RESOLUTION
            )
        )
    )
    app.include_router(api.router)
    app.include_router(auth_routes.router)
    app.include_router(backup_router)
    app.include_router(account_routes.router)
    app.include_router(download_failure_routes.router)
    app.include_router(playback_routes.router)
    app.include_router(mobile_routes.router)
    app.include_router(stream_proxy.router)
    app.include_router(trash_routes.router)
    app.include_router(download_policy_routes.router)
    from downtify.collections_api import (  # noqa: PLC0415
        router as collections_router,
    )

    app.include_router(collections_router)
    from downtify.library_health_api import (  # noqa: PLC0415
        router as library_health_router,
    )

    app.include_router(library_health_router)
    from downtify.lyrics_health_api import (  # noqa: PLC0415
        router as lyrics_health_router,
    )

    app.include_router(lyrics_health_router)
    app.include_router(spotify_sync_api.router)

    @app.get('/list')
    def list_downloads(refresh: bool = False) -> list[str]:
        """Every playable library file: the downloads folder (recursively,
        so per-playlist folders show up), slskd downloads left in place
        (``slskd/...``), extra folders from Settings (``ext/<id>/...``)
        and files known to the track index.

        The directory scan is cached briefly; ``?refresh=true`` forces a
        rescan.
        """
        if refresh:
            api.invalidate_library_paths_cache(drop_entries=True)
        return list_library_paths(api.library_context())

    @app.get('/playlists')
    def list_playlists() -> list[dict]:
        """List downloaded playlists - see
        ``downtify.playlist_listing.list_library_playlists``."""
        ctx = api.library_context()
        return list_library_playlists(
            ctx.download_dir,
            ctx.slskd_dir,
            ctx.extra_dirs,
            stale_ok=True,
        )

    @app.get('/tracks')
    def list_tracks(
        playlist: str = '',
        artist: str = '',
        album: str = '',
        q: str = '',
        limit: int = Query(0, ge=0, le=TRACK_QUERY_LIMIT_MAX),
    ) -> list[dict]:
        """List library tracks with metadata read from embedded tags.

        Powers the player's and Library's "only this artist" / "only
        this album" filters — ``/list`` only has filenames, and album in
        particular isn't reliably derivable from the filename or folder
        layout unless *Organize by artist/album* is on.

        ``?playlist=``, ``?artist=``, ``?album=`` and ``?q=`` return a
        subset so pages that show one list do not download the whole
        library. ``?limit=`` caps that subset (search picker).

        Each row has ``file``, ``artist`` and ``album``, plus ``title``,
        ``has_cover`` and, when the file belongs to a downloaded
        playlist, ``playlists``. Tags are cached in /data per file and
        re-read only when the file's modification time or size changes.
        The assembled listing is reused until audio files are added or
        removed, and is snapshotted so a restart does not walk every
        file again.
        """
        ctx = api.library_context()
        name = str(playlist or '').strip()
        if name:
            found = list_library_playlists(
                ctx.download_dir, ctx.slskd_dir, ctx.extra_dirs
            )
            match = next(
                (
                    item
                    for item in found
                    if str(item.get('name') or '') == name
                ),
                None,
            )
            files = list(match.get('files') or []) if match else []
            tracks = list_entries_for_stored_paths(ctx, files)
        else:
            tracks = listing_for_request(ctx)
            tracks.sort(key=lambda t: t['file'])
        if artist or album or q or limit:
            tracks = filter_library_entries(
                tracks, artist=artist, album=album, q=q, limit=limit
            )
        return tracks

    @app.get('/media/{file_path:path}')
    def serve_media(file_path: str) -> FileResponse:
        """Serve a library file by its library path.

        Covers what the ``/downloads`` static mount can't: slskd downloads
        left in place under the slskd folder (``slskd/...``) and extra
        library folders (``ext/<id>/...``).
        """
        full = resolve_library_file(file_path, api.library_context())
        if full is None:
            raise HTTPException(status_code=404, detail='File not found')
        return FileResponse(
            full,
            media_type=mimetypes.guess_type(str(full))[0]
            or 'application/octet-stream',
        )

    @app.post('/api/library/archive')
    async def prepare_library_archive(
        files: list[str] = Body(..., embed=True),
    ) -> dict:
        """Prepare a ZIP of several library tracks for download.

        Powers the Library page's "Download selected": saving a
        multi-track selection to the machine in front of the user used
        to be one click per track. Returns a single-use ticket the
        browser then navigates to - the file list is too long for a URL,
        and a fetch would have to hold the whole archive in memory.
        """

        if not files:
            raise HTTPException(status_code=400, detail='No files selected')
        if len(files) > MAX_ARCHIVE_FILES:
            raise HTTPException(
                status_code=413,
                detail=(
                    f'Cannot archive more than {MAX_ARCHIVE_FILES} files '
                    'in one request'
                ),
            )

        ctx = api.library_context()

        def _resolve() -> list[tuple[str, Path]]:
            entries: list[tuple[str, Path]] = []
            seen: set[str] = set()
            for raw in files:
                name = str(raw or '').strip().replace('\\', '/')
                if not name or name in seen:
                    continue
                seen.add(name)
                # Resolved and confined to the library roots, which
                # prevents path traversal.
                full = resolve_library_file(name, ctx)
                if full is not None:
                    entries.append((name, full))
            return entries

        entries = await asyncio.to_thread(_resolve)
        if not entries:
            raise HTTPException(status_code=404, detail='No files found')
        token = _ARCHIVE_TICKETS.create(entries)
        logger.info(
            'Library archive: prepared {} of {} requested file(s)',
            len(entries),
            len(files),
        )
        return {
            'token': token,
            'count': len(entries),
            'filename': archive_filename(),
        }

    @app.get('/api/library/archive/{token}')
    def download_library_archive(token: str) -> StreamingResponse:
        """Stream a prepared selection as one ZIP (single use)."""

        entries = _ARCHIVE_TICKETS.pop(token)
        if entries is None:
            raise HTTPException(
                status_code=404, detail='Archive expired or already downloaded'
            )
        name = archive_filename()
        return StreamingResponse(
            stream_library_zip(entries),
            media_type='application/zip',
            headers={
                'Content-Disposition': f'attachment; filename="{name}"',
                # Built on the fly: no length up front, never cached.
                'Cache-Control': 'no-store',
            },
        )

    @app.delete('/delete')
    async def delete_download(file: str, request: Request) -> dict:
        ctx = api.library_context()
        result = await asyncio.to_thread(
            _delete_track_file,
            file,
            DOWNLOAD_DIR.resolve(),
            ctx.slskd_dir,
            ctx.extra_dirs,
        )
        await api.log_activity(request, 'delete', file)
        return await api.after_library_delete({file: result}, result)

    @app.delete('/delete/batch')
    async def delete_downloads_batch(
        request: Request,
        files: list[str] = Body(..., embed=True),
    ) -> dict:
        """Delete several tracks in one request.

        Powers the Library page's multi-select — selecting every track
        matching the active playlist/artist/album filter (including
        ones on other pages) and deleting them all is impractical one
        file at a time. Each file is deleted independently: one bad
        path or a file that's already gone doesn't stop the rest.
        """
        try:
            ctx = api.library_context()
            result = await asyncio.to_thread(
                _delete_tracks_batch,
                files,
                DOWNLOAD_DIR.resolve(),
                ctx.slskd_dir,
                ctx.extra_dirs,
            )
        except ValueError as exc:
            raise HTTPException(status_code=413, detail=str(exc)) from exc
        await api.log_activity(
            request,
            'delete',
            files[0] if len(files) == 1 else f'{len(files)} files',
            {'files': files[:50]},
        )
        return await api.after_library_delete(result['results'], result)

    @app.get('/lyrics')
    def get_lyrics(file: str) -> dict:
        """Lyrics saved with a library track, for the player.

        ``{"synced": "<LRC text>", "plain": "<text>"}`` - the ``.lrc``
        sidecar and the lyrics embedded in the file's tags; either may be
        empty.
        """
        full = resolve_library_file(file, api.library_context())
        if full is None:
            raise HTTPException(status_code=404, detail='File not found')
        return read_track_lyrics(full)

    @app.get('/cover')
    def get_cover(file: str, size: str = ''):
        """A library track's cover. ``size=150|300|600`` (longest side,
        px) serves a scaled copy cached under ``<data>/cover_thumbs``, for
        lists and grids that show it small; without it, the full image."""
        # Resolved and confined to the downloads or slskd folder, which
        # prevents path traversal.
        full = resolve_library_file(file, api.library_context())
        if full is None:
            raise HTTPException(status_code=404, detail='File not found')

        thumbs = api.state.cover_thumbs
        wanted = _cover_size(size)
        # A cover only known to the cover cache (read-only extra folders)
        # has nothing to scale: it falls through to the full image below.
        found = thumbs.get(full, wanted) if wanted and thumbs else None
        if found is not None:
            thumb, thumb_mime, etag = found
            return Response(
                content=thumb,
                media_type=thumb_mime,
                headers={
                    'Cache-Control': 'public, max-age=86400',
                    'ETag': etag,
                },
            )

        data: bytes | None = None
        mime: str | None = None
        cache = api.state.cover_cache
        if cache is not None:
            hit = cache.lookup(file, full)
            if hit is not None:
                data, mime = hit
        if data is None:
            data, mime = _extract_cover(full)
            if data is None:
                raise HTTPException(
                    status_code=404, detail='No embedded cover'
                )
            if api.state.settings.get('cache_cover_art') and cache is not None:
                cache.store(file, full, data, mime or 'image/jpeg')
        return Response(
            content=data,
            media_type=mime or 'image/jpeg',
            headers={
                # Cache by mtime — clients fetch once per file revision.
                'Cache-Control': 'public, max-age=86400',
                'ETag': f'"{int(full.stat().st_mtime)}"',
            },
        )

    @app.get('/playlist-cover')
    def get_playlist_cover(file: str) -> FileResponse:
        """Serve a playlist's own cover art.

        Unlike ``/cover``, which reads a cover out of an audio file's
        tags, this serves the sidecar image saved next to a playlist's
        M3U — the path ``GET /playlists`` reports as ``cover``. Resolved
        and confined to the library folders, which prevents path
        traversal.
        """
        full = resolve_library_image(file, api.library_context())
        if full is None:
            raise HTTPException(status_code=404, detail='File not found')
        return FileResponse(
            full,
            media_type=mimetypes.guess_type(str(full))[0] or 'image/jpeg',
            headers={
                'Cache-Control': 'no-cache',
                'ETag': f'"{full.stat().st_mtime_ns}"',
            },
        )

    app.mount(
        '/downloads',
        LibraryAudioFiles(directory=str(DOWNLOAD_DIR)),
        name='downloads',
    )
    app.mount(
        '/',
        SPAStaticFiles(directory=WEB_GUI_LOCATION, html=True),
        name='static',
    )
    return app


class LibraryAudioFiles(StaticFiles):
    """Refuse media that went to the music trash (upstream PR #512 port).

    ``api.library_context()`` already hides trashed files from catalog
    reads, but the plain file mount serves by path alone — without this
    a trashed song is still playable from an old URL.
    """

    async def get_response(self, path: str, scope: dict) -> Any:
        ctx = api.library_context()
        candidate = (DOWNLOAD_DIR / path).resolve()
        if (
            '.downtify-trash' in candidate.parts
            or path in ctx.hidden_files
            or str(candidate) in ctx.hidden_resolved
        ):
            raise HTTPException(status_code=404)
        return await super().get_response(path, scope)


def _read_library_file(stored: str) -> Optional[Path]:
    """Resolve a library-stored path, refusing trashed media.

    ``api.library_context()`` already hides trashed files from catalog
    reads; this is the same guard for the cover/file read paths.
    """
    ctx = api.library_context()
    full = resolve_library_file(stored, ctx)
    if full is not None and (
        '.downtify-trash' in full.resolve().parts
        or str(full.resolve()) in ctx.hidden_resolved
    ):
        return None
    return full


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog='downtify')
    # The legacy entrypoint passed ``web`` as the subcommand plus a few
    # spotdl-only flags. We accept and ignore the unsupported ones so
    # existing Docker images keep starting cleanly.
    parser.add_argument('mode', nargs='?', default='web')
    parser.add_argument('--host', default=DEFAULT_HOST)
    # Unset: DOWNTIFY_PORT, then the port chosen in Settings, then 8000
    # (downtify/server_port.py).
    parser.add_argument('--port', type=int, default=None)
    parser.add_argument('--log-level', default='info')
    parser.add_argument('--keep-alive', action='store_true')
    parser.add_argument('--keep-sessions', action='store_true')
    parser.add_argument('--web-use-output-dir', action='store_true')
    args, _ = parser.parse_known_args()
    return args


def _auth_reset() -> None:
    """``python main.py auth-reset``: the way back in after a forgotten
    password - the admin ``admin`` gets the password ``downtify`` again
    (and is created, as an admin, if it was deleted or renamed). Other
    users and paired apps are left alone."""

    store = open_auth_store()
    store.reset()
    logger.info(
        'Sign-in reset: sign in as "admin" with the password "downtify", '
        'then change it in Settings.'
    )


def main() -> None:
    args = _parse_args()
    _setup_logging(args.log_level)
    if args.mode == 'auth-reset':
        _auth_reset()
        return None

    _fix_mime_types()
    port, source = resolve_port(args.port, ServerIdentity(DATABASE_DIR).port)
    _LISTEN.update(host=args.host, port=port, source=source)
    write_runtime_port(port)
    app = build_app()

    loop = (
        asyncio.new_event_loop()
        if sys.platform != 'win32'
        else asyncio.ProactorEventLoop()  # type: ignore[attr-defined]
    )
    config = Config(
        app=app,
        host=args.host,
        port=port,
        loop=loop,  # type: ignore[arg-type]
        log_level=args.log_level.lower(),
        log_config=None,
        workers=1,
        # Do not wait on the SPA's keep-alive HTTP / leftover WS.
        # A long wait is what kept answering requests after the first
        # Ctrl+C until a second press set force_exit.
        timeout_graceful_shutdown=1,
    )
    server = _Server(config)

    def stop_for_restart() -> None:
        # serve() returns after a graceful shutdown; __main__ then starts
        # the process again on the new port.
        server.should_exit = True

    set_restart_handler(stop_for_restart)

    logger.info(
        'Starting Downtify {} on http://{}:{}',
        __version__,
        args.host,
        port,
    )
    logger.info('Application log level (Loguru): {}', args.log_level.upper())
    loop.run_until_complete(server.serve())
    return loop


if __name__ == '__main__':
    exit_code = 0
    loop = None
    try:
        loop = main()
    except KeyboardInterrupt:
        # uvicorn.capture_signals re-raises the captured SIGINT after a
        # clean serve(); treat that as a normal exit, not a crash.
        logger.info('Interrupted — exiting')
    except Exception:
        logger.exception('Server exited with an error')
        exit_code = 1
    finally:
        # Force-exit (second Ctrl+C) can skip lifespan; still release the
        # download pool so interpreter exit does not hang on yt-dlp.
        # Idempotent when lifespan already ran shutdown_resources.
        try:
            if loop is not None:
                loop.run_until_complete(api.shutdown_resources())
        except Exception:
            logger.exception('Shutdown cleanup failed')
        api.release_thread_pools()
        if exit_code == 0 and restart_wanted():
            # A new port from Settings: the same process starts over.
            logger.info('Restarting Downtify')
            os.execv(sys.executable, [sys.executable, *sys.argv])
        # Skip threading._python_exit joins on in-flight yt-dlp / iTunes
        # / cover-fetch workers. Without this the process stays alive
        # (and can look like it is still serving) until a second Ctrl+C.
        # Do not loop.close() first — that waits on the same pools.
        os._exit(exit_code)
