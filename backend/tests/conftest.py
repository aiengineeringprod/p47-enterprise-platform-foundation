"""Shared fixtures. DB-backed tests need TEST_DATABASE_URL naming a database whose name contains p47_test.

Without it those tests skip; the unit tests always run. Each DB test drops and recreates the schema.
"""

from __future__ import annotations

import os

import httpx
import pytest

from app.db import apply_schema, drop_schema, make_engine
from app.main import create_app
from tests.support import mint_keys, settings_for


@pytest.fixture(scope="session")
def db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; database tests skipped")
    if "p47_test" not in url:
        raise RuntimeError("TEST_DATABASE_URL must name a database containing p47_test")
    return url


@pytest.fixture(scope="session")
def keys() -> dict[tuple[str, str], str]:
    return mint_keys()


@pytest.fixture
async def engine(db_url):
    eng = make_engine(db_url)
    await drop_schema(eng)
    await apply_schema(eng)
    yield eng
    await eng.dispose()


@pytest.fixture
async def app(db_url, keys):
    settings = settings_for(db_url, keys)
    engine = make_engine(db_url)
    await drop_schema(engine)
    application = create_app(settings, engine)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
