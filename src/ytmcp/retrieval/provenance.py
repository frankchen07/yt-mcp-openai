from uuid import UUID

from ytmcp.db import repo
from ytmcp.retrieval.search_passages import retrieve_passages


def _group_by_video(rows: list[dict]) -> list[dict]:
    grouped: dict[UUID, dict] = {}
    for r in rows:
        vid = r["video_id"]
        entry = grouped.setdefault(
            vid,
            {
                "video_id": str(vid),
                "video_title": r["video_title"],
                "creator_name": r["creator_name"],
                "published_at": r["published_at"].isoformat() if r["published_at"] else None,
                "url": r["video_url"],
                "timestamps": [],
            },
        )
        entry["timestamps"].append(
            {"start": float(r["start_seconds"]), "end": float(r["end_seconds"])}
        )
    return list(grouped.values())


async def get_primary_sources(
    passage_ids: list[str] | None = None,
    query: str | None = None,
    source_id: str | None = None,
) -> dict:
    if passage_ids:
        rows = await repo.get_passages_by_ids([UUID(p) for p in passage_ids])
    elif query and source_id:
        source = await repo.get_source(UUID(source_id))
        if source is None:
            return {"sources": []}
        embedding_result = await retrieve_passages(UUID(source_id), query, top_k=8)
        passage_ids_from_query = [p["passage_id"] for p in embedding_result["passages"]]
        rows = await repo.get_passages_by_ids([UUID(p) for p in passage_ids_from_query])
    else:
        return {"sources": []}

    return {"sources": _group_by_video(rows)}
