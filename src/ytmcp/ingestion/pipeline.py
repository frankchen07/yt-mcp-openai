import asyncio
import os
import uuid as uuid_module
from uuid import UUID

from ytmcp.config import settings
from ytmcp.db import repo
from ytmcp.ingestion.chunking import chunk_segments
from ytmcp.ingestion.embeddings import embed_texts
from ytmcp.ingestion.transcribe import transcribe_audio
from ytmcp.youtube.adapter import CaptionSegment
from ytmcp.youtube.ytdlp_adapter import YtDlpAdapter

_adapter = YtDlpAdapter()


async def discover_videos(creator_id: UUID, channel_url: str) -> list[dict]:
    stubs = await asyncio.to_thread(_adapter.list_videos, channel_url)
    videos = [
        {"youtube_video_id": s.youtube_video_id, "title": s.title, "url": s.url}
        for s in stubs
    ]
    return await repo.upsert_videos(creator_id, videos)


async def ingest_video(video: dict) -> None:
    video_id = video["id"]
    details = await asyncio.to_thread(_adapter.get_video_details, video["url"])

    await repo.update_video_metadata(
        video_id,
        title=details.title,
        published_at=details.published_at,
        duration_seconds=details.duration_seconds,
        language=details.caption_language,
    )

    if details.captions:
        await _index_transcript(
            video_id=video_id,
            video_youtube_id=video["youtube_video_id"],
            video_url=video["url"],
            video_title=details.title or video["title"],
            published_at=details.published_at,
            language=details.caption_language,
            source_type="caption",
            segments=details.captions,
        )
        return

    segments, language = await _transcribe_with_whisper(video_id, video["url"])
    if not segments:
        await repo.update_video_status(video_id, "missing_transcript")
        return

    await _index_transcript(
        video_id=video_id,
        video_youtube_id=video["youtube_video_id"],
        video_url=video["url"],
        video_title=details.title or video["title"],
        published_at=details.published_at,
        language=language,
        source_type="whisper",
        segments=segments,
    )


async def _transcribe_with_whisper(
    video_id: UUID, video_url: str
) -> tuple[list[CaptionSegment], str | None]:
    await repo.update_video_status(video_id, "transcribing")
    os.makedirs(settings.scratch_dir, exist_ok=True)
    audio_path_template = os.path.join(settings.scratch_dir, uuid_module.uuid4().hex)

    audio_path: str | None = None
    try:
        audio_path = await asyncio.to_thread(
            _adapter.download_audio, video_url, audio_path_template
        )
        return await asyncio.to_thread(transcribe_audio, audio_path)
    finally:
        if audio_path and os.path.exists(audio_path):
            os.remove(audio_path)


async def _index_transcript(
    *,
    video_id: UUID,
    video_youtube_id: str,
    video_url: str,
    video_title: str | None,
    published_at,
    language: str | None,
    source_type: str,
    segments: list[CaptionSegment],
) -> None:
    raw_segments = [
        {"start": s.start_seconds, "end": s.end_seconds, "text": s.text} for s in segments
    ]
    transcript = await repo.upsert_transcript(video_id, source_type, language, raw_segments)

    await repo.update_video_status(video_id, "chunking")
    chunks = chunk_segments(segments)

    await repo.update_video_status(video_id, "embedding")
    embeddings = await asyncio.to_thread(embed_texts, [c.text for c in chunks])

    passages = [
        {
            "video_id": video_id,
            "transcript_id": transcript["id"],
            "chunk_index": c.chunk_index,
            "text": c.text,
            "start_seconds": c.start_seconds,
            "end_seconds": c.end_seconds,
            "token_count": c.token_count,
            "embedding": emb,
            "video_youtube_id": video_youtube_id,
            "video_url": video_url,
            "video_title": video_title,
            "published_at": published_at,
            "language": language,
        }
        for c, emb in zip(chunks, embeddings)
    ]
    await repo.bulk_insert_passages(passages)
    await repo.update_video_status(video_id, "indexed")
