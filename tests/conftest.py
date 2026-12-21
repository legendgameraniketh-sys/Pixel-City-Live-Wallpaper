import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixel_city.config import Settings
from pixel_city.session import Session


@pytest.fixture
def settings():
    return Settings(world_size="small", ai_enabled=False)


@pytest.fixture
def session(tmp_path, settings):
    s = Session.create(settings, tmp_path, seed=5, size=64, start_hour=8)
    yield s
    s.store.close()
