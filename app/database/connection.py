"""PostgreSQL connection and LangGraph checkpointer setup with graceful fallback."""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from langgraph.checkpoint.memory import MemorySaver

from app.config import get_settings

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = logging.getLogger(__name__)
_MEMORY_CHECKPOINTER = MemorySaver()


def normalize_sqlalchemy_url(database_url: str) -> str:
    """Normalize local or Render PostgreSQL URLs for async SQLAlchemy + psycopg."""
    url = database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


@asynccontextmanager
async def get_checkpointer() -> AsyncIterator[Any]:
    """Yield an AsyncPostgresSaver if PostgreSQL is reachable, else fallback to MemorySaver."""
    settings = get_settings()
    if not settings.database_url:
        logger.warning("DATABASE_URL not configured; using in-memory checkpointer.")
        yield _MEMORY_CHECKPOINTER
        return

    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(settings.database_url) as checkpointer:
            await checkpointer.setup()
            yield checkpointer
    except Exception as exc:
        logger.warning("PostgreSQL checkpointer unavailable (%s); falling back to MemorySaver.", exc)
        yield _MEMORY_CHECKPOINTER



async def check_db_health() -> dict[str, str]:
    """Check PostgreSQL connectivity for health reporting."""
    settings = get_settings()
    if not settings.database_url:
        return {"database": "unconfigured (using memory fallback)"}

    try:
        import psycopg

        async with await psycopg.AsyncConnection.connect(
            settings.database_url, connect_timeout=3
        ) as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT 1")
                await cur.fetchone()

        return {"database": "connected"}

    except Exception as exc:
        logger.exception("PostgreSQL health check failed")
        return {"database": f"unavailable ({type(exc).__name__})"}
