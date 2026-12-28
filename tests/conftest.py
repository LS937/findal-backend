"""Tests need a local Redis (docker compose up -d valkey) but no paid APIs.

Environment is set before any project import: load_dotenv() never overrides it,
so tests use Redis DB 14 and a throwaway Qdrant folder, not your real data.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest
import redis

_tmp = tempfile.mkdtemp(prefix="agent_tests_")
os.environ.update(
    REDIS_URL="redis://localhost:6379/14",
    OPENAI_API_KEY="test", LINKUP_API_KEY="test", YOUTUBE_API_KEY="test",
    MONGODB_URI="mongodb://unused.invalid", MEM0_TELEMETRY="False",
    MEM0_DIR=_tmp, QDRANT_PATH=os.path.join(_tmp, "qdrant"), QDRANT_HOST="", QDRANT_URL="",
)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def store():
    from queue_setup.connection import redis_conn
    from queue_setup.stream_store import StreamStore
    try:
        redis_conn.ping()
    except redis.ConnectionError:
        pytest.skip("Redis is not running")
    assert redis_conn.connection_pool.connection_kwargs["db"] == 14
    redis_conn.flushdb()
    yield StreamStore(redis_conn)
    redis_conn.flushdb()
