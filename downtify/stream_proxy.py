"""Playing a track straight from YouTube through this server.

``GET /api/stream/file`` waits for the whole download before the first
byte, so a cold track takes seconds to start. This module proxies the
direct audio URL the server already resolves instead: the browser's
``Range`` header goes to YouTube and the bytes come back as they arrive,
so playback starts on the first chunk and seeking works.

The resolved URL carries a signature and is bound to the server's IP, so
it is cached here (never sent to the browser) and refreshed once when
YouTube answers ``403`` because the signature expired.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from downtify import api, stream

router = APIRouter()

#: How long a resolved direct URL is reused before asking YouTube again.
URL_TTL = 30 * 60.0
#: Most video ids kept in the URL cache.
MAX_ENTRIES = 500
#: Upstream headers passed to the browser as they come.
_FORWARD = (
    'content-type',
    'content-length',
    'content-range',
    'accept-ranges',
)
#: Status codes that mean the cached signature expired.
_STALE = (403, 404, 410)
#: Hosts a resolved URL may point at. yt-dlp only ever returns these, but
#: the proxy fetches whatever it is handed, so anything else is refused.
_TRUSTED_HOSTS = (
    'googlevideo.com',
    'youtube.com',
    'ytimg.com',
    'googleusercontent.com',
)


class DirectUrlCache:
    """video id -> (direct url, resolved at), refreshed on demand."""

    def __init__(self, ttl: float = URL_TTL) -> None:
        self._ttl = ttl
        self._items: dict[str, tuple[str, float]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def peek(self, video_id: str) -> str:
        item = self._items.get(video_id)
        if item is None or time.monotonic() - item[1] > self._ttl:
            return ''
        return item[0]

    async def get(
        self,
        video_id: str,
        load: Callable[[], dict[str, Any]],
        *,
        refresh: bool = False,
    ) -> str:
        """The video's current URL, resolving it when missing or stale."""

        ready = '' if refresh else self.peek(video_id)
        if ready:
            return ready
        lock = self._locks.setdefault(video_id, asyncio.Lock())
        async with lock:
            ready = '' if refresh else self.peek(video_id)
            if ready:
                return ready
            info = await asyncio.to_thread(load)
            url = str(info.get('url') or '')
            if not url:
                raise ValueError(
                    'YouTube gave nothing to stream for this track'
                )
            if len(self._items) >= MAX_ENTRIES:
                self._prune()
            self._items[video_id] = (url, time.monotonic())
            return url

    def _prune(self) -> None:
        now = time.monotonic()
        keep = {
            video_id: item
            for video_id, item in self._items.items()
            if now - item[1] <= self._ttl
        }
        if len(keep) >= MAX_ENTRIES:
            # Everything is fresh: drop the oldest half anyway, or the
            # cache (and its per-id locks) would grow without a bound.
            newest = sorted(
                keep.items(), key=lambda pair: pair[1][1], reverse=True
            )
            keep = dict(newest[: MAX_ENTRIES // 2])
        self._items = keep
        self._locks = {
            video_id: lock
            for video_id, lock in self._locks.items()
            if video_id in keep
        }


def _trusted(url: str) -> bool:
    host = (urlsplit(url).hostname or '').lower()
    return any(
        host == allowed or host.endswith(f'.{allowed}')
        for allowed in _TRUSTED_HOSTS
    )


def _limit_and_id(video_id: str, duration: float) -> str:
    try:
        vid = stream.clean_video_id(video_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    limit = api._max_track_duration_seconds()
    if limit and duration > limit:
        raise HTTPException(
            status_code=400, detail=stream.too_long_detail(limit)
        )
    return vid


def _resolved(video_id: str) -> Callable[[], dict[str, Any]]:
    cookies = stream.resolve_cookies_file(api.state.cookies_store)

    def load() -> dict[str, Any]:
        return stream.stream_url_for_video(video_id, cookies_file=cookies)

    return load


def _cache() -> DirectUrlCache:
    cache = api.state.stream_urls
    if cache is None:
        raise HTTPException(
            status_code=503, detail='Streaming is not ready yet'
        )
    return cache


async def _resolve(
    cache: DirectUrlCache, video_id: str, *, refresh: bool
) -> str:
    try:
        url = await cache.get(
            video_id, _resolved(video_id), refresh=refresh
        )
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not _trusted(url):
        raise HTTPException(
            status_code=503, detail='YouTube gave an unexpected address'
        )
    return url


@router.get('/api/stream/warm')
async def stream_warm(
    video_id: str = Query(..., min_length=1, max_length=64),
    duration: float = Query(0, ge=0),
) -> dict[str, bool]:
    """Resolve a track's URL ahead of time so its first byte is instant."""

    vid = _limit_and_id(video_id, duration)
    await _resolve(_cache(), vid, refresh=False)
    return {'ready': True}


@router.get('/api/stream/proxy')
async def stream_proxy(
    request: Request,
    video_id: str = Query(..., min_length=1, max_length=64),
    duration: float = Query(0, ge=0),
) -> StreamingResponse:
    """The track's audio, proxied with HTTP Range support."""

    vid = _limit_and_id(video_id, duration)
    cache = _cache()
    url = await _resolve(cache, vid, refresh=False)

    client = httpx.AsyncClient(
        timeout=httpx.Timeout(10.0, read=60.0, write=10.0, pool=10.0),
        follow_redirects=True,
    )
    headers = {'user-agent': 'Mozilla/5.0', 'accept-encoding': 'identity'}
    given_range = request.headers.get('range')
    if given_range:
        headers['range'] = given_range

    response: httpx.Response | None = None
    for attempt in (0, 1):
        if attempt:
            url = await _resolve(cache, vid, refresh=True)
        try:
            response = await client.send(
                client.build_request('GET', url, headers=headers), stream=True
            )
        except httpx.HTTPError as exc:
            await client.aclose()
            raise HTTPException(
                status_code=503, detail='YouTube is unreachable'
            ) from exc
        if response.status_code in _STALE and attempt == 0:
            await response.aclose()
            response = None
            continue
        break

    if response is None or response.status_code not in {200, 206}:
        if response is not None:
            await response.aclose()
        await client.aclose()
        raise HTTPException(
            status_code=503, detail='YouTube did not serve the audio'
        )

    out = {
        name: response.headers[name]
        for name in _FORWARD
        if name in response.headers
    }
    out.setdefault('accept-ranges', 'bytes')
    out['cache-control'] = 'private, max-age=3600'

    async def body():
        try:
            async for chunk in response.aiter_bytes(64 * 1024):
                yield chunk
        finally:
            await _close(client, response)

    # The background task covers a stream the generator never started
    # (the client left right after the headers); closing twice is safe.
    return StreamingResponse(
        body(),
        status_code=response.status_code,
        headers=out,
        background=BackgroundTask(_close, client, response),
    )


async def _close(client: httpx.AsyncClient, response: httpx.Response) -> None:
    with contextlib.suppress(Exception):
        await response.aclose()
    with contextlib.suppress(Exception):
        await client.aclose()
