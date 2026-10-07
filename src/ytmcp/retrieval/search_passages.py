import asyncio
import math
from uuid import UUID

from ytmcp.db import repo
from ytmcp.ingestion.embeddings import embed_texts

SIMILARITY_FLOOR_DISTANCE = 0.6
SCOPE_RELEVANCE_THRESHOLD_DISTANCE = 0.6
SCOPE_WEIGHT = 0.25
K_FETCH_MULTIPLIER = 5
K_FETCH_MIN = 50
DEFAULT_MAX_PER_VIDEO = 2
TIE_BAND = 0.03

# scope embeddings rarely change (only on update_source_scope) and are cheap
# to keep around; cache by source id, invalidated on scope_version bump.
_scope_embedding_cache: dict[UUID, tuple[int, list[float]]] = {}


async def _get_scope_embedding(source: dict) -> list[float]:
    cached = _scope_embedding_cache.get(source["id"])
    if cached and cached[0] == source["scope_version"]:
        return cached[1]
    vec = (await asyncio.to_thread(embed_texts, [source["scope_description"]]))[0]
    _scope_embedding_cache[source["id"]] = (source["scope_version"], vec)
    return vec


def _blend(query_vec: list[float], scope_vec: list[float], weight: float) -> list[float]:
    combined = [q + weight * s for q, s in zip(query_vec, scope_vec)]
    norm = math.sqrt(sum(x * x for x in combined)) or 1.0
    return [x / norm for x in combined]


def _select_diverse(rows: list[dict], top_k: int, max_per_video: int) -> list[dict]:
    """Greedy selection over similarity-ordered candidates: cap results per
    video so a corpus-wide question can't collapse onto one video's chunks,
    tie-breaking near-equal matches toward more recent videos without ever
    dropping older evidence from consideration."""

    def sort_key(r: dict) -> tuple[int, float]:
        bucket = round(r["distance"] / TIE_BAND)
        recency = -(r["published_at"].timestamp() if r["published_at"] else 0)
        return (bucket, recency)

    ordered = sorted(rows, key=sort_key)

    selected: list[dict] = []
    per_video_count: dict[UUID, int] = {}
    for r in ordered:
        vid = r["video_id"]
        if per_video_count.get(vid, 0) >= max_per_video:
            continue
        selected.append(r)
        per_video_count[vid] = per_video_count.get(vid, 0) + 1
        if len(selected) >= top_k:
            break
    return selected


def _timestamp_url(video_url: str, start_seconds) -> str:
    sep = "&" if "?" in video_url else "?"
    return f"{video_url}{sep}t={int(start_seconds)}s"


def _to_passage_dict(row: dict) -> dict:
    return {
        "passage_id": str(row["id"]),
        "video_id": str(row["video_id"]),
        "video_title": row["video_title"],
        "video_url": row["video_url"],
        "start_seconds": float(row["start_seconds"]),
        "end_seconds": float(row["end_seconds"]),
        "timestamp_url": _timestamp_url(row["video_url"], row["start_seconds"]),
        "text": row["text"],
        "published_at": row["published_at"].isoformat() if row["published_at"] else None,
        "language": row["language"],
        "relevance_score": 1 - float(row["distance"]),
    }


async def retrieve_passages(
    source_id: UUID, query: str, top_k: int = 8, max_per_video: int = DEFAULT_MAX_PER_VIDEO
) -> dict:
    source = await repo.get_source(source_id)
    if source is None:
        return {"evidence_state": "no_evidence_in_corpus", "passages": [], "distinct_video_count": 0}

    query_vec = (await asyncio.to_thread(embed_texts, [query]))[0]
    k_fetch = max(K_FETCH_MIN, top_k * K_FETCH_MULTIPLIER)

    raw_rows = await repo.search_passages(source["creator_id"], query_vec, limit=k_fetch)
    if not raw_rows or raw_rows[0]["distance"] > SIMILARITY_FLOOR_DISTANCE:
        return {"evidence_state": "no_evidence_in_corpus", "passages": [], "distinct_video_count": 0}

    scope_vec = await _get_scope_embedding(source)
    effective_vec = _blend(query_vec, scope_vec, SCOPE_WEIGHT)
    boosted_rows = await repo.search_passages(source["creator_id"], effective_vec, limit=k_fetch)

    selected = _select_diverse(boosted_rows, top_k, max_per_video)
    passages = [_to_passage_dict(r) for r in selected]

    scope_distance = await repo.passage_distance_to_vector(raw_rows[0]["id"], scope_vec)
    evidence_state = (
        "evidence_outside_scope"
        if scope_distance > SCOPE_RELEVANCE_THRESHOLD_DISTANCE
        else "evidence_found"
    )

    distinct_video_count = len({p["video_id"] for p in passages})
    return {
        "evidence_state": evidence_state,
        "passages": passages,
        "distinct_video_count": distinct_video_count,
    }
