import os
from collections.abc import AsyncGenerator, Generator

import pytest

from app.core.config import get_settings
from app.core.database import engine


@pytest.fixture(autouse=True)
def reset_settings_cache() -> Generator[None, None, None]:
    """Ensure get_settings() cache is cleared before and after every test."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
async def dispose_global_engine() -> AsyncGenerator[None, None]:
    """Dispose the shared asyncpg pool cleanly before the session event loop closes."""
    yield
    await engine.dispose()


@pytest.fixture
def env_override() -> Generator[dict[str, str], None, None]:
    """Helper fixture to temporarily override environment variables."""
    original: dict[str, str | None] = {}
    updates: dict[str, str] = {}

    class _Tracker(dict):
        def __setitem__(self, key: str, value: str) -> None:
            if key not in original:
                original[key] = os.environ.get(key)
            os.environ[key] = value
            super().__setitem__(key, value)

    tracker = _Tracker(updates)
    yield tracker
    for key, prev in original.items():
        if prev is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = prev
