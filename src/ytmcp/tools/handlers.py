import asyncio
from typing import TypedDict
from uuid import UUID

from ytmcp.db import repo
from ytmcp.ingestion import worker
from ytmcp.ingestion.pipeline import discover_videos
from ytmcp.retrieval.context import get_video_context as _get_video_context
from ytmcp.retrieval.provenance import get_primary_sources as _get_primary_sources
from ytmcp.retrieval.search_passages import _timestamp_url, retrieve_passages
from ytmcp.retrieval.search_videos import search_videos as _search_videos
from ytmcp.youtube.ytdlp_adapter import YtDlpAdapter

_adapter = YtDlpAdapter()


def _video_counts_response(counts: dict[str, int]) -> dict:
    return {**counts, "total": sum(counts.values())}


def _format_timestamp(seconds: float) -> str:
    total = int(seconds)
    minutes, secs = divmod(total, 60)
    return f"{minutes}:{secs:02d}"


class SearchResultItem(TypedDict):
    id: str
    title: str
    url: str


class SearchOutput(TypedDict):
    results: list[SearchResultItem]


class FetchMetadata(TypedDict):
    creator: str
    published_at: str | None
    video_id: str


class FetchOutput(TypedDict):
    id: str
    title: str
    text: str
    url: str
    metadata: FetchMetadata


async def list_creator_sources() -> dict:
    """List every creator source already connected on this server.

    Call this FIRST whenever a question is about a specific YouTube creator's
    opinions, reviews, or recommendations — before answering from general
    knowledge or browsing the web, and before calling create_creator_source.
    If a matching creator is already listed here, use retrieve_creator_passages
    against its source_id instead of guessing or searching the web.
    """
    rows = await repo.list_sources()
    return {
        "sources": [
            {
                "source_id": str(r["id"]),
                "creator_name": r["display_name"],
                "channel_url": r["channel_url"],
                "scope_description": r["scope_description"],
                "status": r["status"],
            }
            for r in rows
        ]
    }


async def create_creator_source(channel_url_or_id: str, scope_description: str) -> dict:
    """Connect a new YouTube creator's channel as a queryable knowledge source.

    Check list_creator_sources first — if this creator is already connected,
    reuse its existing source_id instead of calling this again. Ingestion runs
    asynchronously in the background; poll get_source_status with the returned
    source_id until overall_status is "ready" before querying it.
    """
    channel = await asyncio.to_thread(_adapter.resolve_channel, channel_url_or_id)
    creator = await repo.upsert_creator(channel.channel_id, channel.channel_url, channel.display_name)

    source = await repo.get_source_by_creator(creator["id"])
    if source is None:
        source = await repo.create_source(creator["id"], scope_description)

    job = await repo.create_job(source["id"], "initial_ingest")
    worker.spawn(worker.process_job(job["id"]))

    return {
        "source_id": str(source["id"]),
        "job_id": str(job["id"]),
        "status": "processing",
    }


async def get_source_status(source_id: str) -> dict:
    """Check ingestion progress for a creator source (video counts, job status).

    Poll this after create_creator_source or refresh_creator_channel until
    overall_status is "ready" — retrieval tools only see videos that have
    finished indexing.
    """
    source = await repo.get_source(UUID(source_id))
    if source is None:
        return {"error": f"no source found with id {source_id}"}

    counts = await repo.get_video_status_counts(source["creator_id"])
    job = await repo.get_latest_job_by_source(source["id"])

    return {
        "source_id": str(source["id"]),
        "overall_status": source["status"],
        "video_counts": _video_counts_response(counts),
        "current_job": (
            {
                "job_id": str(job["id"]),
                "status": job["status"],
                "processed_videos": job["processed_videos"],
                "total_videos": job["total_videos"],
            }
            if job
            else None
        ),
        "scope_description": source["scope_description"],
        "last_refreshed_at": (
            source["last_refreshed_at"].isoformat() if source["last_refreshed_at"] else None
        ),
    }


async def retrieve_creator_passages(
    source_id: str, query: str, top_k: int = 8, max_per_video: int = 2
) -> dict:
    """Retrieve grounded transcript evidence from a creator's indexed videos.

    This is the primary tool for answering any question about what a creator
    has said, reviewed, or recommended — call it instead of relying on general
    knowledge or web browsing once a source is "ready". Check evidence_state:
    "no_evidence_in_corpus" means say so explicitly rather than guessing;
    "evidence_outside_scope" means the passages returned are a weaker match,
    say so; "evidence_found" means the passages are solid grounding. Never
    present a synthesized recommendation as an explicit creator quote unless
    the passage text actually supports it.
    """
    return await retrieve_passages(UUID(source_id), query, top_k=top_k, max_per_video=max_per_video)


async def get_video_context(video_id: str, around_seconds: float, window_seconds: int = 120) -> dict:
    """Fetch a wider transcript window around a timestamp in one video.

    Use this after retrieve_creator_passages when a retrieved passage seems
    ambiguous or decontextualized, to confirm what the creator actually meant
    before using it as evidence.
    """
    return await _get_video_context(UUID(video_id), around_seconds, window_seconds)


async def get_primary_sources(
    passage_ids: list[str] | None = None,
    query: str | None = None,
    source_id: str | None = None,
) -> dict:
    """Resolve passages (or a fresh query) back to citable video/timestamp links.

    Call this whenever the user asks "where did you get that" or "show me the
    source" — returns the creator, video title, publish date, URL, and
    timestamp ranges so the user can verify the primary source themselves.
    """
    return await _get_primary_sources(passage_ids=passage_ids, query=query, source_id=source_id)


async def search_creator_videos(source_id: str, query: str, limit: int = 10) -> dict:
    """Find which of a creator's videos are most relevant to a topic.

    Use this for broad discovery (e.g. "which videos discuss X") before
    drilling into specific evidence with retrieve_creator_passages or
    get_video_context.
    """
    return await _search_videos(UUID(source_id), query, limit=limit)


async def update_source_scope(source_id: str, new_scope_description: str) -> dict:
    """Update a source's natural-language topic scope without re-ingesting.

    Use this to narrow or broaden what retrieval prioritizes (e.g. "also
    include grinders and puck prep") — it never deletes or re-processes
    already-ingested videos.
    """
    source = await repo.update_source_scope(UUID(source_id), new_scope_description)
    return {
        "source_id": str(source["id"]),
        "scope_description": source["scope_description"],
        "scope_version": source["scope_version"],
        "status": "updated",
    }


async def refresh_creator_channel(source_id: str) -> dict:
    """Check a creator's channel for new videos and ingest only what's new.

    Use this when the user wants up-to-date coverage (e.g. "has this creator
    published anything new") rather than assuming the indexed corpus is
    current — refresh is manual, not automatic.
    """
    source = await repo.get_source(UUID(source_id))
    if source is None:
        return {"error": f"no source found with id {source_id}"}
    creator = await repo.get_creator(source["creator_id"])

    new_videos = await discover_videos(creator["id"], creator["channel_url"])
    await repo.touch_source_refreshed(source["id"])

    job = await repo.create_job(source["id"], "refresh")
    worker.spawn(worker.process_job(job["id"]))

    return {
        "source_id": str(source["id"]),
        "job_id": str(job["id"]),
        "status": "processing",
        "new_videos_discovered": len(new_videos),
    }


async def delete_creator_source(source_id: str, confirm: bool = False) -> dict:
    """Permanently delete a creator source and all its indexed data.

    Destructive and irreversible. Call with confirm=false first (the default)
    to check what would be deleted; only pass confirm=true once the user has
    explicitly confirmed they want it gone.
    """
    source = await repo.get_source(UUID(source_id))
    if source is None:
        return {"error": f"no source found with id {source_id}"}
    if not confirm:
        return {"source_id": source_id, "status": "confirmation_required"}

    counts = await repo.delete_creator_cascade(source["creator_id"])
    return {"source_id": source_id, "status": "deleted", **counts}


async def search(query: str) -> SearchOutput:
    """Search every connected creator's indexed video transcripts for passages relevant to a query.

    Call this whenever a question needs grounded evidence from a connected
    YouTube creator's videos, before falling back to general knowledge or web
    browsing. Follow up with fetch using a result's id to get the full passage
    text before citing or answering from it.
    """
    sources = await repo.list_sources()
    if not sources:
        return {"results": []}

    candidates: list[tuple[float, dict, str]] = []
    for source in sources:
        result = await retrieve_passages(source["id"], query, top_k=5)
        for passage in result["passages"]:
            candidates.append((passage["relevance_score"], passage, source["display_name"]))

    candidates.sort(key=lambda c: c[0], reverse=True)
    top = candidates[:10]

    return {
        "results": [
            {
                "id": passage["passage_id"],
                "title": (
                    f"{creator_name} — {passage['video_title']} "
                    f"({_format_timestamp(passage['start_seconds'])})"
                ),
                "url": passage["timestamp_url"],
            }
            for _, passage, creator_name in top
        ]
    }


async def fetch(id: str) -> FetchOutput:
    """Retrieve the full transcript passage and citation details for one search result id.

    Call this after search, using an id from its results, to get the complete
    passage text and timestamped video URL before citing or answering from it.
    """
    rows = await repo.get_passages_by_ids([UUID(id)])
    if not rows:
        return {
            "id": id,
            "title": "Not found",
            "text": "",
            "url": "",
            "metadata": {"creator": "", "published_at": None, "video_id": ""},
        }

    row = rows[0]
    timestamp = _format_timestamp(float(row["start_seconds"]))
    return {
        "id": str(row["id"]),
        "title": f"{row['creator_name']} — {row['video_title']} ({timestamp})",
        "text": row["text"],
        "url": _timestamp_url(row["video_url"], row["start_seconds"]),
        "metadata": {
            "creator": row["creator_name"],
            "published_at": row["published_at"].isoformat() if row["published_at"] else None,
            "video_id": str(row["video_id"]),
        },
    }
