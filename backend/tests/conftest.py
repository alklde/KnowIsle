from __future__ import annotations

import os
import shutil
from pathlib import Path

TEST_DB = Path("/tmp/knowass_test.db")
TEST_STORAGE = Path("/tmp/knowass_test_storage")

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB}"
os.environ["STORAGE_DIR"] = str(TEST_STORAGE)
os.environ["REDIS_URL"] = "redis://localhost:6379/15"
os.environ["QDRANT_URL"] = "http://localhost:6333"
os.environ["AUTO_MIGRATE"] = "false"
os.environ["JWT_SECRET"] = "test-only-jwt-secret-please-change-0123456789"
os.environ["ENCRYPTION_KEY"] = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
os.environ["APP_ENV"] = "test"
os.environ["ALLOW_REGISTRATION"] = "true"
os.environ["RATE_LIMIT_BACKEND"] = "memory"
os.environ["LLM_VISION_ENABLED"] = "true"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "adminpass"
os.environ["EMBEDDING_PROVIDER"] = "hashing"
os.environ["EMBEDDING_DIM"] = "256"
os.environ["VECTORSTORE_PROVIDER"] = "memory"

import httpx  # noqa: E402
import pytest_asyncio  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.providers.registry import _memory_store  # noqa: E402


@pytest_asyncio.fixture(autouse=True)
async def prepare_database():
    settings.embedding_provider = "hashing"
    settings.embedding_dim = 256
    settings.vectorstore_provider = "memory"
    settings.storage_dir = str(TEST_STORAGE)
    if TEST_STORAGE.exists():
        shutil.rmtree(TEST_STORAGE)
    _memory_store._collections.clear()  # noqa: SLF001

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def register(client: httpx.AsyncClient, username: str, password: str = "pass1234"):
    resp = await client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["access_token"]


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
