from uuid import UUID

from ytmcp.db import repo


async def get_video_context(video_id: UUID, around_seconds: float, window_seconds: int = 120) -> dict:
    video = await repo.get_video(video_id)
    transcript = await repo.get_transcript_by_video(video_id)
    if not video or not transcript:
        return {"error": f"no transcript available for video {video_id}"}

    half = window_seconds / 2
    window_start = max(0.0, around_seconds - half)
    window_end = around_seconds + half

    segments = transcript["raw_segments"]
    matched = [s for s in segments if s["end"] >= window_start and s["start"] <= window_end]
    text = " ".join(s["text"] for s in matched)

    return {
        "video_id": str(video["id"]),
        "video_title": video["title"],
        "video_url": video["url"],
        "published_at": video["published_at"].isoformat() if video["published_at"] else None,
        "window_start": matched[0]["start"] if matched else window_start,
        "window_end": matched[-1]["end"] if matched else window_end,
        "text": text,
    }
