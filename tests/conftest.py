import pytest_asyncio

from ytmcp.db.connection import close_pool, get_pool, open_pool


@pytest_asyncio.fixture
async def db_pool():
    await open_pool()
    pool = get_pool()
    yield pool
    async with pool.connection() as conn:
        await conn.execute(
            "TRUNCATE creator, creator_source, video, transcript, passage, "
            "ingestion_job, ingestion_job_video RESTART IDENTITY CASCADE"
        )
    await close_pool()
