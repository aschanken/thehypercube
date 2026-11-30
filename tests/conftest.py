"""Keeps the tests off this machine's own settings."""
import pytest


@pytest.fixture(autouse=True)
def no_live_presets_of_ones_own(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_LIVE_PRESETS", str(tmp_path / "no-live-presets.json"))
