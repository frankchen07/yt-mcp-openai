import os
from datetime import datetime, timezone

from ytmcp.config import settings
from ytmcp.db import repo
from ytmcp.ingestion import pipeline
from ytmcp.youtube.adapter import VideoDetails

# A real, tiny (19s), stable public video. We monkeypatch caption discovery to
# force the no-captions branch deterministically (caption availability on a
# real video can change over time), while letting the real download + real
# faster-whisper transcription run for genuine end-to-end coverage.
_TEST_VIDEO_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"


async def test_video_without_captions_falls_back_to_whisper(db_pool, monkeypatch):
    def fake_get_video_details(video_url: str) -> VideoDetails:
        return VideoDetails(
            title="Me at the zoo",
            published_at=datetime(2005, 4, 24, tzinfo=timezone.utc),
            duration_seconds=19,
            captions=None,
            caption_language=None,
        )

    monkeypatch.setattr(pipeline._adapter, "get_video_details", fake_get_video_details)

    creator = await repo.upsert_creator("UC_whisper_test", "https://youtube.com/@whispertest", None)
    videos = await repo.upsert_videos(
        creator["id"],
        [{"youtube_video_id": "jNQXAC9IVRw", "url": _TEST_VIDEO_URL, "title": "Me at the zoo"}],
    )
    video = videos[0]

    await pipeline.ingest_video(video)

    updated = await repo.get_video(video["id"])
    assert updated["ingestion_status"] == "indexed"

    transcript = await repo.get_transcript_by_video(video["id"])
    assert transcript["source_type"] == "whisper"
    assert len(transcript["raw_segments"]) > 0

    # audio must never be retained after transcription (no permanent archival)
    leftovers = os.listdir(settings.scratch_dir) if os.path.isdir(settings.scratch_dir) else []
    assert leftovers == []
