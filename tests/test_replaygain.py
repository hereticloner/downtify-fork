"""ReplayGain measurement and tagging. Offline."""

from __future__ import annotations

import subprocess

import pytest

from downtify import replaygain

LOUDNORM = """
[Parsed_loudnorm_0 @ 0x1]
{
\t"input_i" : "-24.13",
\t"input_tp" : "-2.00",
\t"input_lra" : "7.10",
\t"input_thresh" : "-34.06",
\t"output_i" : "-18.00",
\t"output_tp" : "-0.10",
\t"output_lra" : "7.10",
\t"output_thresh" : "-28.02",
\t"normalization_type" : "dynamic",
\t"target_offset" : "0.00"
}
"""


def test_measured_gain_uses_the_18_lufs_target(monkeypatch, tmp_path):
    seen: dict = {}

    def fake_run(args, **kwargs):
        seen['args'] = args
        return subprocess.CompletedProcess(args, 0, '', LOUDNORM)

    monkeypatch.setattr(replaygain.shutil, 'which', lambda name: '/ffmpeg')
    monkeypatch.setattr(replaygain.subprocess, 'run', fake_run)

    measured = replaygain.measured_gain(tmp_path / 'song.mp3')

    gain, peak = measured
    assert gain == pytest.approx(6.13)
    assert peak == pytest.approx(10 ** (-2.0 / 20))
    assert 'loudnorm=print_format=json' in seen['args']


def test_measured_gain_returns_none_for_silence(monkeypatch, tmp_path):
    silence = LOUDNORM.replace('-24.13', '-91.00')
    monkeypatch.setattr(replaygain.shutil, 'which', lambda name: '/ffmpeg')
    monkeypatch.setattr(
        replaygain.subprocess,
        'run',
        lambda args, **kwargs: subprocess.CompletedProcess(
            args, 0, '', silence
        ),
    )
    assert replaygain.measured_gain(tmp_path / 'silent.mp3') is None


def test_embed_skips_without_ffmpeg(monkeypatch, tmp_path):
    monkeypatch.setattr(replaygain.shutil, 'which', lambda name: None)
    replaygain.embed(tmp_path / 'song.mp3')
