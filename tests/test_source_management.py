from ytmcp.db import repo
from ytmcp.ingestion import worker
from ytmcp.tools import handlers


async def test_update_source_scope_does_not_create_job(db_pool):
    creator = await repo.upsert_creator("UC_scope_test", "https://youtube.com/@scopetest", None)
    source = await repo.create_source(creator["id"], "espresso machines")

    before_job = await repo.get_latest_job_by_source(source["id"])
    assert before_job is None

    updated = await handlers.update_source_scope(
        str(source["id"]), "espresso machines and grinders"
    )
    assert updated["scope_version"] == 2
    assert updated["scope_description"] == "espresso machines and grinders"

    after_job = await repo.get_latest_job_by_source(source["id"])
    assert after_job is None  # scope update never triggers ingestion


async def test_refresh_discovers_only_new_videos_without_duplicating(db_pool, monkeypatch):
    spawned = []

    def fake_spawn(coro):
        spawned.append(coro)
        coro.close()

    monkeypatch.setattr(worker, "spawn", fake_spawn)

    creator = await repo.upsert_creator(
        "UC4QobU6STFB0P71PMvOGN5A", "https://www.youtube.com/@jawed", "jawed"
    )
    source = await repo.create_source(creator["id"], "test scope")

    # simulate an already-known video so a real refresh should find zero *new* ones
    await repo.upsert_videos(
        creator["id"],
        [
            {
                "youtube_video_id": "jNQXAC9IVRw",
                "url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                "title": "Me at the zoo",
            }
        ],
    )

    result = await handlers.refresh_creator_channel(str(source["id"]))
    assert result["new_videos_discovered"] == 0  # the real channel has exactly this one video

    videos = await repo.get_videos_by_creator(creator["id"])
    assert len(videos) == 1  # no duplicate row created

    refreshed_source = await repo.get_source(source["id"])
    assert refreshed_source["last_refreshed_at"] is not None
    assert len(spawned) == 1


async def test_delete_creator_source_cascades(db_pool):
    creator = await repo.upsert_creator("UC_delete_test", "https://youtube.com/@deletetest", None)
    source = await repo.create_source(creator["id"], "test scope")
    videos = await repo.upsert_videos(
        creator["id"], [{"youtube_video_id": "vidX", "url": "https://youtu.be/vidX", "title": "X"}]
    )

    unconfirmed = await handlers.delete_creator_source(str(source["id"]), confirm=False)
    assert unconfirmed["status"] == "confirmation_required"
    assert await repo.get_creator(creator["id"]) is not None  # nothing deleted yet

    result = await handlers.delete_creator_source(str(source["id"]), confirm=True)
    assert result["status"] == "deleted"
    assert result["videos_deleted"] == 1

    assert await repo.get_creator(creator["id"]) is None
    assert await repo.get_source(source["id"]) is None
    assert await repo.get_video(videos[0]["id"]) is None
