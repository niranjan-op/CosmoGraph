import pytest

from src.kc.core.db import engine


@pytest.fixture(autouse=True)
async def _dispose_db_pool_after_test():
    """Each async test runs in its own event loop; pooled asyncpg connections opened in one loop
    break the next test that reuses them ("Event loop is closed"). Close the pool in the loop that opened it."""
    yield
    await engine.dispose()
