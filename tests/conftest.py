import pytest

from hypercube.config import settings


@pytest.fixture(autouse=True)
def no_added_rooms(tmp_path_factory, monkeypatch):
    """Every test starts with an empty added-rooms folder, whatever the machine's local/rooms/ holds."""
    d = tmp_path_factory.mktemp("added-rooms")
    monkeypatch.setattr(settings, "rooms_dir", d)
    monkeypatch.setenv("HC_ROOMS_DIR", str(d))
    return d
