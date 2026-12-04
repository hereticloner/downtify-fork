"""ReplayGain tags, measured with ffmpeg's EBU R128 loudness scan."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from mutagen.flac import FLAC
from mutagen.id3 import ID3, TXXX
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4FreeForm
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

logger = logging.getLogger(__name__)

#: ReplayGain 2.0 reference loudness: a track at this integrated loudness
#: needs no gain.
TARGET_LUFS = -18.0

_JSON_BLOCK = re.compile(r'\{[^{}]*"input_i"[^{}]*\}', re.S)


def measured_gain(path: Path) -> Optional[tuple[float, float]]:
    """``(gain_db, peak)`` for *path*, or ``None`` when it can't be measured.

    *gain_db* is the ReplayGain 2.0 track gain (``-18 LUFS`` target) and
    *peak* the linear true peak, both from one ffmpeg loudness scan.
    """

    if shutil.which('ffmpeg') is None:
        return None
    try:
        result = subprocess.run(
            [
                'ffmpeg',
                '-hide_banner',
                '-nostats',
                '-i',
                str(path),
                '-af',
                'loudnorm=print_format=json',
                '-f',
                'null',
                '-',
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=300,
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning('ReplayGain: loudness scan failed for %s', path)
        return None
    match = _JSON_BLOCK.search(result.stderr or '')
    if match is None:
        return None
    try:
        data = json.loads(match.group(0))
        integrated = float(data['input_i'])
        true_peak = float(data['input_tp'])
    except (KeyError, TypeError, ValueError):
        return None
    if integrated <= -70 or true_peak <= -70:
        # Silence or an unreadable stream: no useful gain.
        return None
    return TARGET_LUFS - integrated, 10 ** (true_peak / 20)


def write_tags(path: Path, gain_db: float, peak: float) -> None:
    """Write ``REPLAYGAIN_TRACK_GAIN``/``_PEAK`` to *path*, by container."""

    gain = f'{gain_db:+.2f} dB'
    peak_value = f'{peak:.6f}'
    suffix = path.suffix.lower().lstrip('.')

    if suffix == 'mp3':
        audio = MP3(str(path), ID3=ID3)
        if audio.tags is None:
            audio.add_tags()
        for name, value in (
            ('REPLAYGAIN_TRACK_GAIN', gain),
            ('REPLAYGAIN_TRACK_PEAK', peak_value),
        ):
            audio.tags.delall(f'TXXX:{name}')
            audio.tags.add(TXXX(encoding=3, desc=name, text=value))
        audio.save()
    elif suffix in {'m4a', 'mp4', 'aac'}:
        audio = MP4(str(path))
        for name, value in (
            ('REPLAYGAIN_TRACK_GAIN', gain),
            ('REPLAYGAIN_TRACK_PEAK', peak_value),
        ):
            audio[f'----:com.apple.iTunes:{name}'] = [
                MP4FreeForm(value.encode('utf-8'))
            ]
        audio.save()
    elif suffix == 'flac':
        audio = FLAC(str(path))
        audio['REPLAYGAIN_TRACK_GAIN'] = gain
        audio['REPLAYGAIN_TRACK_PEAK'] = peak_value
        audio.save()
    elif suffix in {'ogg', 'opus'}:
        audio = (
            OggOpus(str(path)) if suffix == 'opus' else OggVorbis(str(path))
        )
        audio['REPLAYGAIN_TRACK_GAIN'] = gain
        audio['REPLAYGAIN_TRACK_PEAK'] = peak_value
        audio.save()


def embed(path: Path) -> None:
    """Measure *path* and write its ReplayGain tags. Never raises."""

    try:
        measured: Any = measured_gain(path)
        if measured is None:
            return
        write_tags(path, *measured)
    except Exception:
        logger.exception('ReplayGain: tagging failed for %s', path)
