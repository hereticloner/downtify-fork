"""Tests for the direct-URL proxy: ``GET /api/stream/proxy``.

yt-dlp and YouTube never run: the resolver and the HTTP client are faked.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from downtify import api, stream_proxy
from downtify.stream_proxy import DirectUrlCache


def _request(range_header: str = '') -> Request:
    headers = []
    if range_header:
        headers.append((b'range', range_header.encode()))
    return Request({'type': 'http', 'headers': headers})


def _info(url: str = 'https://r1---sn.googlevideo.com/x') -> dict[str, str]:
    return {'url': url, 'ext': 'm4a'}


def test_url_cache_reuses_a_fresh_url():
    cache = DirectUrlCache()
    calls = []

    def load():
        calls.append(1)
        return _info()

    first = asyncio.run(cache.get('dQw4w9WgXcQ', load))
    second = asyncio.run(cache.get('dQw4w9WgXcQ', load))
    assert first == second == 'https://r1---sn.googlevideo.com/x'
    assert len(calls) == 1


def test_url_cache_refreshes_on_demand():
    cache = DirectUrlCache()
    calls = []

    def load():
        calls.append(1)
        return _info(f'https://r1---sn.googlevideo.com/{len(calls)}')

    asyncio.run(cache.get('dQw4w9WgXcQ', load))
    fresh = asyncio.run(cache.get('dQw4w9WgXcQ', load, refresh=True))
    assert fresh.endswith('/2')
    assert len(calls) == 2


def test_url_cache_shares_one_resolution():
    cache = DirectUrlCache()
    calls = []

    def load():
        calls.append(1)
        return _info()

    async def scenario():
        return await asyncio.gather(
            *(cache.get('dQw4w9WgXcQ', load) for _ in range(3))
        )

    urls = asyncio.run(scenario())
    assert len(set(urls)) == 1
    assert len(calls) == 1


def test_url_cache_expires():
    cache = DirectUrlCache(ttl=0)
    calls = []

    def load():
        calls.append(1)
        return _info()

    asyncio.run(cache.get('dQw4w9WgXcQ', load))
    asyncio.run(cache.get('dQw4w9WgXcQ', load))
    assert len(calls) == 2


def test_url_cache_rejects_an_empty_resolution():
    cache = DirectUrlCache()
    with pytest.raises(ValueError, match='nothing to stream'):
        asyncio.run(cache.get('dQw4w9WgXcQ', lambda: {}))


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str], body: bytes):
        self.status_code = status
        self.headers = httpx.Headers(headers)
        self.body = body
        self.closed = False

    async def aiter_bytes(self, size: int):
        for i in range(0, len(self.body), size):
            yield self.body[i : i + size]

    async def aclose(self):
        self.closed = True


class _FakeClient:
    def __init__(self, responses: list[_FakeResponse]):
        self.responses = responses
        self.calls: list[Any] = []
        self.closed = False

    @staticmethod
    def build_request(method, url, headers=None):
        return {'method': method, 'url': url, 'headers': headers}

    async def send(self, request, stream=True):
        self.calls.append(request)
        return self.responses.pop(0)

    async def aclose(self):
        self.closed = True


@pytest.fixture
def wired(monkeypatch):
    def wire(
        responses: list[_FakeResponse],
        url: str = 'https://r1---sn.googlevideo.com/x',
    ):
        client = _FakeClient(responses)
        monkeypatch.setattr(
            stream_proxy.httpx, 'AsyncClient', lambda **kwargs: client
        )
        monkeypatch.setattr(
            stream_proxy.stream,
            'stream_url_for_video',
            lambda video_id, cookies_file='': _info(url),
        )
        api.state.stream_urls = DirectUrlCache()
        return client

    return wire


def test_proxy_forwards_range_and_body(wired):
    client = wired(
        [
            _FakeResponse(
                206,
                {
                    'content-type': 'audio/mp4',
                    'content-range': 'bytes 0-9/100',
                    'accept-ranges': 'bytes',
                },
                b'0123456789',
            )
        ]
    )

    response = asyncio.run(
        stream_proxy.stream_proxy(
            _request('bytes=0-9'), video_id='dQw4w9WgXcQ', duration=0
        )
    )
    body = b''.join(asyncio.run(_drain(response)))

    assert response.status_code == 206
    assert dict(response.headers)['content-range'] == 'bytes 0-9/100'
    assert body == b'0123456789'
    assert client.calls[0]['headers']['range'] == 'bytes=0-9'
    assert client.closed is True


async def _drain(response) -> list[bytes]:
    return [chunk async for chunk in response.body_iterator]


def test_proxy_refreshes_once_on_a_stale_signature(wired):
    client = wired(
        [
            _FakeResponse(403, {}, b''),
            _FakeResponse(200, {'content-type': 'audio/mp4'}, b'abc'),
        ]
    )

    response = asyncio.run(
        stream_proxy.stream_proxy(
            _request(), video_id='dQw4w9WgXcQ', duration=0
        )
    )
    body = b''.join(asyncio.run(_drain(response)))

    assert response.status_code == 200
    assert body == b'abc'
    assert len(client.calls) == 2


def test_proxy_maps_an_upstream_failure(wired):
    wired([_FakeResponse(403, {}, b''), _FakeResponse(403, {}, b'')])
    with pytest.raises(HTTPException) as caught:
        asyncio.run(
            stream_proxy.stream_proxy(
                _request(), video_id='dQw4w9WgXcQ', duration=0
            )
        )
    assert caught.value.status_code == 503


def test_proxy_refuses_an_unexpected_host(wired):
    wired([], url='https://evil.example/audio')
    with pytest.raises(HTTPException) as caught:
        asyncio.run(
            stream_proxy.stream_proxy(
                _request(), video_id='dQw4w9WgXcQ', duration=0
            )
        )
    assert caught.value.status_code == 503


def test_proxy_rejects_a_bad_id():
    with pytest.raises(HTTPException) as caught:
        asyncio.run(
            stream_proxy.stream_proxy(_request(), video_id='nope', duration=0)
        )
    assert caught.value.status_code == 400


def test_warm_resolves_ahead_of_playback(wired):
    wired([])
    assert asyncio.run(
        stream_proxy.stream_warm(video_id='dQw4w9WgXcQ', duration=0)
    ) == {'ready': True}
