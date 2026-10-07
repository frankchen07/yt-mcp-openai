from ytmcp.db import repo


async def test_creator_and_source_roundtrip(db_pool):
    creator = await repo.upsert_creator("UC123", "https://youtube.com/@test", "Test Creator")
    assert creator["channel_id"] == "UC123"

    fetched = await repo.get_creator_by_channel_id("UC123")
    assert fetched["id"] == creator["id"]

    source = await repo.create_source(creator["id"], "espresso machines")
    assert source["scope_description"] == "espresso machines"
    assert source["scope_version"] == 1

    updated = await repo.update_source_scope(source["id"], "espresso machines and grinders")
    assert updated["scope_version"] == 2
    assert updated["scope_description"] == "espresso machines and grinders"


async def test_video_upsert_is_idempotent(db_pool):
    creator = await repo.upsert_creator("UC456", "https://youtube.com/@test2", None)

    videos = [
        {"youtube_video_id": "vid1", "url": "https://youtu.be/vid1", "title": "Review 1"},
        {"youtube_video_id": "vid2", "url": "https://youtu.be/vid2", "title": "Review 2"},
    ]
    inserted = await repo.upsert_videos(creator["id"], videos)
    assert len(inserted) == 2

    # re-running discovery with the same videos must not create duplicates
    inserted_again = await repo.upsert_videos(creator["id"], videos)
    assert len(inserted_again) == 0

    all_videos = await repo.get_videos_by_creator(creator["id"])
    assert len(all_videos) == 2


async def test_video_status_counts_and_job_tracking(db_pool):
    creator = await repo.upsert_creator("UC789", "https://youtube.com/@test3", None)
    source = await repo.create_source(creator["id"], "cameras")
    videos = await repo.upsert_videos(
        creator["id"],
        [{"youtube_video_id": "vidA", "url": "https://youtu.be/vidA", "title": "A"}],
    )
    video_id = videos[0]["id"]

    counts = await repo.get_video_status_counts(creator["id"])
    assert counts == {"discovered": 1}

    job = await repo.create_job(source["id"], "initial_ingest", total_videos=1)
    await repo.create_job_videos(job["id"], [video_id])

    await repo.update_video_status(video_id, "indexed")
    await repo.update_job_video(job["id"], video_id, "done")
    await repo.update_job(job["id"], status="completed", processed_videos=1)

    refreshed_job = await repo.get_job(job["id"])
    assert refreshed_job["status"] == "completed"
    assert refreshed_job["processed_videos"] == 1

    job_videos = await repo.get_job_videos(job["id"])
    assert job_videos[0]["status"] == "done"

    counts_after = await repo.get_video_status_counts(creator["id"])
    assert counts_after == {"indexed": 1}
