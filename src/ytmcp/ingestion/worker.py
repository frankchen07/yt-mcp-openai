import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from ytmcp.db import repo
from ytmcp.ingestion.pipeline import discover_videos, ingest_video

logger = logging.getLogger(__name__)

_background_tasks: set[asyncio.Task] = set()


def spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)

    def _done(t: asyncio.Task) -> None:
        _background_tasks.discard(t)
        if not t.cancelled() and t.exception():
            logger.exception("background ingestion task failed", exc_info=t.exception())

    task.add_done_callback(_done)
    return task


async def process_job(job_id: UUID) -> None:
    job = await repo.get_job(job_id)
    source = await repo.get_source(job["source_id"])
    creator = await repo.get_creator(source["creator_id"])

    await repo.update_job(job_id, status="running", started_at=datetime.now(timezone.utc))
    await repo.update_source_status(source["id"], "discovering")

    await discover_videos(creator["id"], creator["channel_url"])

    all_videos = await repo.get_videos_by_creator(creator["id"])
    pending = [v for v in all_videos if v["ingestion_status"] == "discovered"]

    await repo.create_job_videos(job_id, [v["id"] for v in pending])
    await repo.update_job(job_id, total_videos=len(pending))
    await repo.update_source_status(source["id"], "processing")

    processed = 0
    failed = 0
    for video in pending:
        try:
            await ingest_video(video)
            await repo.update_job_video(job_id, video["id"], "done")
            processed += 1
        except Exception as exc:
            await repo.update_video_status(video["id"], "failed", error=str(exc))
            await repo.update_job_video(job_id, video["id"], "failed", str(exc))
            failed += 1
        await repo.update_job(job_id, processed_videos=processed, failed_videos=failed)

    await repo.update_job(
        job_id,
        status="completed_with_errors" if failed else "completed",
        finished_at=datetime.now(timezone.utc),
    )
    await repo.update_source_status(source["id"], "ready")
