from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector import Vector
from psycopg.rows import dict_row
from psycopg.types.json import Json

from ytmcp.db.connection import get_pool

Row = dict[str, Any]


# ── creator ──────────────────────────────────────────────────────────────

async def upsert_creator(channel_id: str, channel_url: str, display_name: str | None) -> Row:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                INSERT INTO creator (channel_id, channel_url, display_name)
                VALUES (%s, %s, %s)
                ON CONFLICT (channel_id) DO UPDATE SET display_name = EXCLUDED.display_name
                RETURNING *
                """,
                (channel_id, channel_url, display_name),
            )
            return await cur.fetchone()


async def get_creator_by_channel_id(channel_id: str) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM creator WHERE channel_id = %s", (channel_id,))
            return await cur.fetchone()


async def get_creator(creator_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM creator WHERE id = %s", (creator_id,))
            return await cur.fetchone()


# ── creator_source ───────────────────────────────────────────────────────

async def create_source(creator_id: UUID, scope_description: str) -> Row:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                INSERT INTO creator_source (creator_id, scope_description)
                VALUES (%s, %s)
                RETURNING *
                """,
                (creator_id, scope_description),
            )
            return await cur.fetchone()


async def get_source(source_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM creator_source WHERE id = %s", (source_id,))
            return await cur.fetchone()


async def list_sources() -> list[Row]:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT cs.*, c.channel_id, c.channel_url, c.display_name
                FROM creator_source cs
                JOIN creator c ON c.id = cs.creator_id
                ORDER BY cs.created_at DESC
                """
            )
            return await cur.fetchall()


async def get_source_by_creator(creator_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM creator_source WHERE creator_id = %s", (creator_id,))
            return await cur.fetchone()


async def update_source_status(source_id: UUID, status: str) -> None:
    async with get_pool().connection() as conn:
        await conn.execute(
            "UPDATE creator_source SET status = %s, updated_at = now() WHERE id = %s",
            (status, source_id),
        )


async def update_source_scope(source_id: UUID, new_scope_description: str) -> Row:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                UPDATE creator_source
                SET scope_description = %s, scope_version = scope_version + 1, updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (new_scope_description, source_id),
            )
            return await cur.fetchone()


async def touch_source_refreshed(source_id: UUID) -> None:
    async with get_pool().connection() as conn:
        await conn.execute(
            "UPDATE creator_source SET last_refreshed_at = now(), updated_at = now() WHERE id = %s",
            (source_id,),
        )


# ── video ────────────────────────────────────────────────────────────────

async def upsert_videos(creator_id: UUID, videos: list[dict]) -> list[Row]:
    """Insert newly-discovered videos, skipping ones already known (idempotent).
    Returns only the rows that were newly inserted."""
    if not videos:
        return []
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            inserted: list[Row] = []
            for v in videos:
                await cur.execute(
                    """
                    INSERT INTO video (
                        creator_id, youtube_video_id, title, url,
                        published_at, duration_seconds, language
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (creator_id, youtube_video_id) DO NOTHING
                    RETURNING *
                    """,
                    (
                        creator_id,
                        v["youtube_video_id"],
                        v.get("title"),
                        v["url"],
                        v.get("published_at"),
                        v.get("duration_seconds"),
                        v.get("language"),
                    ),
                )
                row = await cur.fetchone()
                if row:
                    inserted.append(row)
            return inserted


async def get_videos_by_creator(creator_id: UUID) -> list[Row]:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT * FROM video WHERE creator_id = %s ORDER BY published_at DESC NULLS LAST",
                (creator_id,),
            )
            return await cur.fetchall()


async def get_video(video_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM video WHERE id = %s", (video_id,))
            return await cur.fetchone()


async def get_video_status_counts(creator_id: UUID) -> dict[str, int]:
    async with get_pool().connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT ingestion_status, count(*) FROM video WHERE creator_id = %s GROUP BY ingestion_status",
                (creator_id,),
            )
            rows = await cur.fetchall()
            return {status: count for status, count in rows}


async def update_video_metadata(
    video_id: UUID,
    title: str | None,
    published_at: datetime | None,
    duration_seconds: int | None,
    language: str | None,
) -> None:
    async with get_pool().connection() as conn:
        await conn.execute(
            """
            UPDATE video
            SET title = COALESCE(%s, title),
                published_at = COALESCE(%s, published_at),
                duration_seconds = COALESCE(%s, duration_seconds),
                language = COALESCE(%s, language)
            WHERE id = %s
            """,
            (title, published_at, duration_seconds, language, video_id),
        )


async def update_video_status(
    video_id: UUID, status: str, error: str | None = None, bump_attempts: bool = False
) -> None:
    async with get_pool().connection() as conn:
        await conn.execute(
            f"""
            UPDATE video
            SET ingestion_status = %s,
                ingestion_error = %s,
                last_ingested_at = CASE WHEN %s = 'indexed' THEN now() ELSE last_ingested_at END
                {", ingestion_attempts = ingestion_attempts + 1" if bump_attempts else ""}
            WHERE id = %s
            """,
            (status, error, status, video_id),
        )


# ── transcript ───────────────────────────────────────────────────────────

async def upsert_transcript(
    video_id: UUID, source_type: str, language: str | None, raw_segments: list[dict]
) -> Row:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                INSERT INTO transcript (video_id, source_type, language, raw_segments)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (video_id) DO UPDATE SET
                    source_type = EXCLUDED.source_type,
                    language = EXCLUDED.language,
                    raw_segments = EXCLUDED.raw_segments,
                    created_at = now()
                RETURNING *
                """,
                (video_id, source_type, language, Json(raw_segments)),
            )
            return await cur.fetchone()


async def get_transcript_by_video(video_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM transcript WHERE video_id = %s", (video_id,))
            return await cur.fetchone()


# ── passage ──────────────────────────────────────────────────────────────

async def bulk_insert_passages(passages: list[dict]) -> int:
    if not passages:
        return 0
    async with get_pool().connection() as conn:
        async with conn.cursor() as cur:
            await cur.executemany(
                """
                INSERT INTO passage (
                    video_id, transcript_id, chunk_index, text,
                    start_seconds, end_seconds, token_count, embedding,
                    video_youtube_id, video_url, video_title, published_at, language
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (video_id, chunk_index) DO NOTHING
                """,
                [
                    (
                        p["video_id"],
                        p["transcript_id"],
                        p["chunk_index"],
                        p["text"],
                        p["start_seconds"],
                        p["end_seconds"],
                        p.get("token_count"),
                        Vector(p["embedding"]),
                        p["video_youtube_id"],
                        p["video_url"],
                        p.get("video_title"),
                        p.get("published_at"),
                        p.get("language"),
                    )
                    for p in passages
                ],
            )
            return len(passages)


async def search_passages(creator_id: UUID, query_embedding: list[float], limit: int) -> list[Row]:
    vec = Vector(query_embedding)
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT p.*, c.display_name AS creator_name, (p.embedding <=> %s) AS distance
                FROM passage p
                JOIN video v ON v.id = p.video_id
                JOIN creator c ON c.id = v.creator_id
                WHERE v.creator_id = %s AND v.ingestion_status = 'indexed'
                ORDER BY p.embedding <=> %s
                LIMIT %s
                """,
                (vec, creator_id, vec, limit),
            )
            return await cur.fetchall()


async def passage_distance_to_vector(passage_id: UUID, vector: list[float]) -> float:
    vec = Vector(vector)
    async with get_pool().connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT (embedding <=> %s) FROM passage WHERE id = %s", (vec, passage_id)
            )
            row = await cur.fetchone()
            return row[0]


async def get_passages_by_ids(passage_ids: list[UUID]) -> list[Row]:
    if not passage_ids:
        return []
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT p.*, c.display_name AS creator_name
                FROM passage p
                JOIN video v ON v.id = p.video_id
                JOIN creator c ON c.id = v.creator_id
                WHERE p.id = ANY(%s)
                """,
                (passage_ids,),
            )
            return await cur.fetchall()


# ── ingestion_job / ingestion_job_video ─────────────────────────────────

async def delete_creator_cascade(creator_id: UUID) -> dict:
    async with get_pool().connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT count(*) FROM video WHERE creator_id = %s", (creator_id,))
            video_count = (await cur.fetchone())[0]
            await cur.execute(
                """
                SELECT count(*) FROM passage p
                JOIN video v ON v.id = p.video_id
                WHERE v.creator_id = %s
                """,
                (creator_id,),
            )
            passage_count = (await cur.fetchone())[0]
            await cur.execute("DELETE FROM creator WHERE id = %s", (creator_id,))
    return {"videos_deleted": video_count, "passages_deleted": passage_count}


async def create_job(source_id: UUID, job_type: str, total_videos: int = 0) -> Row:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                INSERT INTO ingestion_job (source_id, job_type, total_videos)
                VALUES (%s, %s, %s)
                RETURNING *
                """,
                (source_id, job_type, total_videos),
            )
            return await cur.fetchone()


async def get_latest_job_by_source(source_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                SELECT * FROM ingestion_job
                WHERE source_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (source_id,),
            )
            return await cur.fetchone()


async def get_job(job_id: UUID) -> Row | None:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute("SELECT * FROM ingestion_job WHERE id = %s", (job_id,))
            return await cur.fetchone()


async def update_job(
    job_id: UUID,
    status: str | None = None,
    total_videos: int | None = None,
    processed_videos: int | None = None,
    failed_videos: int | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    error_summary: str | None = None,
) -> None:
    fields = {
        "status": status,
        "total_videos": total_videos,
        "processed_videos": processed_videos,
        "failed_videos": failed_videos,
        "started_at": started_at,
        "finished_at": finished_at,
        "error_summary": error_summary,
    }
    fields = {k: v for k, v in fields.items() if v is not None}
    if not fields:
        return
    set_clause = ", ".join(f"{k} = %s" for k in fields)
    async with get_pool().connection() as conn:
        await conn.execute(
            f"UPDATE ingestion_job SET {set_clause} WHERE id = %s",
            (*fields.values(), job_id),
        )


async def create_job_videos(job_id: UUID, video_ids: list[UUID]) -> None:
    if not video_ids:
        return
    async with get_pool().connection() as conn:
        async with conn.cursor() as cur:
            await cur.executemany(
                """
                INSERT INTO ingestion_job_video (job_id, video_id)
                VALUES (%s, %s)
                ON CONFLICT (job_id, video_id) DO NOTHING
                """,
                [(job_id, vid) for vid in video_ids],
            )


async def update_job_video(
    job_id: UUID, video_id: UUID, status: str, error: str | None = None
) -> None:
    async with get_pool().connection() as conn:
        await conn.execute(
            """
            UPDATE ingestion_job_video
            SET status = %s, last_error = %s, attempts = attempts + 1, updated_at = now()
            WHERE job_id = %s AND video_id = %s
            """,
            (status, error, job_id, video_id),
        )


async def get_job_videos(job_id: UUID) -> list[Row]:
    async with get_pool().connection() as conn:
        async with conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "SELECT * FROM ingestion_job_video WHERE job_id = %s", (job_id,)
            )
            return await cur.fetchall()
