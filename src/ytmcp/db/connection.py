from psycopg_pool import AsyncConnectionPool
from pgvector.psycopg import register_vector_async

from ytmcp.config import settings

_pool: AsyncConnectionPool | None = None


async def _configure(conn):
    await register_vector_async(conn)


def get_pool() -> AsyncConnectionPool:
    global _pool
    if _pool is None:
        _pool = AsyncConnectionPool(
            settings.database_url,
            open=False,
            configure=_configure,
        )
    return _pool


async def open_pool() -> None:
    await get_pool().open(wait=True)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
