from ytmcp.db import repo
from ytmcp.ingestion import worker


async def test_one_failed_video_does_not_fail_whole_job(db_pool, monkeypatch):
    creator = await repo.upsert_creator("UC_reliability_test", "https://youtube.com/@reltest", None)
    source = await repo.create_source(creator["id"], "test scope")
    videos = await repo.upsert_videos(
        creator["id"],
        [
            {"youtube_video_id": "good1", "url": "https://youtu.be/good1", "title": "Good"},
            {"youtube_video_id": "bad1", "url": "https://youtu.be/bad1", "title": "Bad"},
        ],
    )
    good_video = next(v for v in videos if v["youtube_video_id"] == "good1")
    bad_video = next(v for v in videos if v["youtube_video_id"] == "bad1")

    async def fake_discover(creator_id, channel_url):
        return []  # videos already seeded above; skip real network discovery

    async def fake_ingest(video):
        if video["youtube_video_id"] == "bad1":
            raise RuntimeError("simulated ingestion failure")
        await repo.update_video_status(video["id"], "indexed")

    monkeypatch.setattr(worker, "discover_videos", fake_discover)
    monkeypatch.setattr(worker, "ingest_video", fake_ingest)

    job = await repo.create_job(source["id"], "initial_ingest")
    await worker.process_job(job["id"])

    refreshed_job = await repo.get_job(job["id"])
    assert refreshed_job["status"] == "completed_with_errors"
    assert refreshed_job["processed_videos"] == 1
    assert refreshed_job["failed_videos"] == 1

    refreshed_source = await repo.get_source(source["id"])
    assert refreshed_source["status"] == "ready"

    good_row = await repo.get_video(good_video["id"])
    bad_row = await repo.get_video(bad_video["id"])
    assert good_row["ingestion_status"] == "indexed"
    assert bad_row["ingestion_status"] == "failed"
    assert bad_row["ingestion_error"] == "simulated ingestion failure"


async def test_all_videos_succeeding_yields_completed_status(db_pool, monkeypatch):
    creator = await repo.upsert_creator("UC_reliability_test2", "https://youtube.com/@reltest2", None)
    source = await repo.create_source(creator["id"], "test scope")
    await repo.upsert_videos(
        creator["id"],
        [{"youtube_video_id": "good1", "url": "https://youtu.be/good1", "title": "Good"}],
    )

    async def fake_discover(creator_id, channel_url):
        return []

    async def fake_ingest(video):
        await repo.update_video_status(video["id"], "indexed")

    monkeypatch.setattr(worker, "discover_videos", fake_discover)
    monkeypatch.setattr(worker, "ingest_video", fake_ingest)

    job = await repo.create_job(source["id"], "initial_ingest")
    await worker.process_job(job["id"])

    refreshed_job = await repo.get_job(job["id"])
    assert refreshed_job["status"] == "completed"
    assert refreshed_job["failed_videos"] == 0
