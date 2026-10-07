import asyncio
from uuid import UUID

from ytmcp.db import repo
from ytmcp.ingestion.embeddings import embed_texts
from ytmcp.retrieval.search_passages import SIMILARITY_FLOOR_DISTANCE

K_FETCH_MULTIPLIER = 10
K_FETCH_MIN = 100


async def search_videos(source_id: UUID, query: str, limit: int = 10) -> dict:
    source = await repo.get_source(source_id)
    if source is None:
        return {"evidence_state": "no_evidence_in_corpus", "videos": []}

    query_vec = (await asyncio.to_thread(embed_texts, [query]))[0]
    k_fetch = max(K_FETCH_MIN, limit * K_FETCH_MULTIPLIER)
    rows = await repo.search_passages(source["creator_id"], query_vec, limit=k_fetch)

    if not rows or rows[0]["distance"] > SIMILARITY_FLOOR_DISTANCE:
        return {"evidence_state": "no_evidence_in_corpus", "videos": []}

    by_video: dict[UUID, dict] = {}
    for r in rows:
        vid = r["video_id"]
        entry = by_video.setdefault(
            vid,
            {
                "video_id": str(vid),
                "title": r["video_title"],
                "url": r["video_url"],
                "published_at": r["published_at"].isoformat() if r["published_at"] else None,
                "_best_distance": r["distance"],
                "matched_passage_count": 0,
            },
        )
        entry["matched_passage_count"] += 1
        entry["_best_distance"] = min(entry["_best_distance"], r["distance"])

    videos = sorted(by_video.values(), key=lambda v: v["_best_distance"])[:limit]
    for v in videos:
        v["relevance_score"] = 1 - v.pop("_best_distance")

    return {"evidence_state": "evidence_found", "videos": videos}
