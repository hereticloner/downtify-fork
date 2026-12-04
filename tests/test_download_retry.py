"""YouTube's transient reload refusal and a full disk (issues #767, #760)."""

from __future__ import annotations

import errno

import pytest

from downtify import downloader


def test_reload_error_is_recognised():
    assert downloader._is_reload_error(
        RuntimeError('ERROR: The page needs to be reloaded')
    )
    assert not downloader._is_reload_error(RuntimeError('video unavailable'))


def test_a_reload_refusal_is_retried_once(monkeypatch, tmp_path):
    calls: list[int] = []

    class _FakeYDL:
        def __init__(self, opts):
            self.params = {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        @staticmethod
        def add_post_processor(*args, **kwargs):
            return None

        @staticmethod
        def download(urls):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('ERROR: The page needs to be reloaded')
            (tmp_path / 'Artist - Song.mp3').write_bytes(b'audio')

    monkeypatch.setattr(downloader.yt_dlp, 'YoutubeDL', _FakeYDL)
    dl = downloader.Downloader(download_dir=tmp_path, audio_format='mp3')

    path = dl.fetch_audio(
        'vid',
        tmp_path,
        'Artist - Song',
        song={'name': 'Song'},
    )

    assert len(calls) == 2
    assert path.name == 'Artist - Song.mp3'


def test_another_failure_is_not_retried(monkeypatch, tmp_path):
    calls: list[int] = []

    class _FakeYDL:
        def __init__(self, opts):
            self.params = {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        @staticmethod
        def add_post_processor(*args, **kwargs):
            return None

        @staticmethod
        def download(urls):
            calls.append(1)
            raise RuntimeError('Video unavailable')

    monkeypatch.setattr(downloader.yt_dlp, 'YoutubeDL', _FakeYDL)
    dl = downloader.Downloader(download_dir=tmp_path)

    with pytest.raises(RuntimeError, match='Video unavailable'):
        dl.fetch_audio('vid', tmp_path, 'x', song={'name': 'Song'})
    assert len(calls) == 1


def test_a_full_disk_is_named_not_retried(monkeypatch, tmp_path):
    class _FakeYDL:
        def __init__(self, opts):
            self.params = {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        @staticmethod
        def add_post_processor(*args, **kwargs):
            return None

        @staticmethod
        def download(urls):
            raise OSError(errno.ENOSPC, 'No space left on device')

    monkeypatch.setattr(downloader.yt_dlp, 'YoutubeDL', _FakeYDL)
    dl = downloader.Downloader(download_dir=tmp_path)

    with pytest.raises(RuntimeError, match='disk is full'):
        dl.fetch_audio('vid', tmp_path, 'x', song={'name': 'Song'})
