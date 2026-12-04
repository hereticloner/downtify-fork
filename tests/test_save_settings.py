"""Tests for _save_settings: atomic write with mode 0600."""
from __future__ import annotations

import json
import stat

from downtify.api import _save_settings


def test_save_settings_writes_mode_0600(tmp_path):
    path = tmp_path / 'settings.json'
    settings = {'audio_providers': []}
    _save_settings(path, settings)
    assert path.exists()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == settings
    assert not (tmp_path / 'settings.json.tmp').exists()
