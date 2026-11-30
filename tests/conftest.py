"""Keeps the tests off this machine's own settings."""
import pytest

from hypercube.config import settings


@pytest.fixture(autouse=True)
def no_live_presets_of_ones_own(tmp_path, monkeypatch):
    monkeypatch.setenv("HC_LIVE_PRESETS", str(tmp_path / "no-live-presets.json"))


@pytest.fixture(autouse=True)
def no_added_rooms(tmp_path_factory, monkeypatch):
    """Every test starts with an empty added-rooms folder, whatever the machine's local/rooms/ holds."""
    d = tmp_path_factory.mktemp("added-rooms")
    monkeypatch.setattr(settings, "rooms_dir", d)
    monkeypatch.setenv("HC_ROOMS_DIR", str(d))
    return d


@pytest.fixture(autouse=True)
def no_preset_files(tmp_path_factory, monkeypatch):
    """Every test starts with an empty preset drop-in folder, whatever the machine's local/presets/ holds."""
    d = tmp_path_factory.mktemp("preset-files")
    monkeypatch.setattr(settings, "presets_dir", d)
    monkeypatch.setenv("HC_PRESETS_DIR", str(d))
    return d
