from datetime import datetime, timezone

from ytmcp.db import repo
from ytmcp.ingestion.embeddings import embed_texts
from ytmcp.retrieval.search_passages import retrieve_passages
from ytmcp.retrieval.search_videos import search_videos


async def _seed_video_with_passages(creator_id, yt_id, title, texts, published_at):
    videos = await repo.upsert_videos(
        creator_id, [{"youtube_video_id": yt_id, "url": f"https://youtu.be/{yt_id}", "title": title}]
    )
    video = videos[0]
    await repo.update_video_metadata(
        video["id"], title=title, published_at=published_at, duration_seconds=60, language="en"
    )
    raw_segments = [{"start": i * 5.0, "end": i * 5.0 + 4.0, "text": t} for i, t in enumerate(texts)]
    transcript = await repo.upsert_transcript(video["id"], "caption", "en", raw_segments)
    embeddings = embed_texts(texts)
    passages = [
        {
            "video_id": video["id"],
            "transcript_id": transcript["id"],
            "chunk_index": i,
            "text": t,
            "start_seconds": i * 5.0,
            "end_seconds": i * 5.0 + 4.0,
            "token_count": len(t.split()),
            "embedding": emb,
            "video_youtube_id": yt_id,
            "video_url": f"https://youtu.be/{yt_id}",
            "video_title": title,
            "published_at": published_at,
            "language": "en",
        }
        for i, (t, emb) in enumerate(zip(texts, embeddings))
    ]
    await repo.bulk_insert_passages(passages)
    await repo.update_video_status(video["id"], "indexed")
    return video


async def test_diversity_caps_results_per_video(db_pool):
    creator = await repo.upsert_creator("UC_diversity_test", "https://youtube.com/@divtest", None)
    source = await repo.create_source(creator["id"], "espresso machines")

    espresso_texts = [
        "This espresso machine has a fantastic fast warm up time and steams milk quickly.",
        "The build quality of this espresso machine is excellent and it warms up fast.",
        "I really like how quickly this espresso maker heats up for the first shot.",
        "Milk steaming on this machine is smooth and the warm up time is impressively short.",
    ]

    # one video with 4 near-duplicate passages, all highly relevant
    await _seed_video_with_passages(
        creator["id"], "vidA", "Espresso Machine Review A", espresso_texts,
        datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    # a second video so diversity has somewhere else to go
    await _seed_video_with_passages(
        creator["id"], "vidB", "Espresso Machine Review B",
        ["Another great espresso machine with quick warm up and easy milk steaming."],
        datetime(2022, 1, 1, tzinfo=timezone.utc),
    )

    result = await retrieve_passages(
        source["id"], "fast warm up espresso machine for milk drinks", top_k=6, max_per_video=2
    )

    assert result["evidence_state"] == "evidence_found"
    per_video: dict[str, int] = {}
    for p in result["passages"]:
        per_video[p["video_id"]] = per_video.get(p["video_id"], 0) + 1
    assert all(count <= 2 for count in per_video.values())
    assert len(per_video) >= 2  # diversity actually kicked in, not all from one video


async def test_unrelated_query_returns_no_evidence(db_pool):
    creator = await repo.upsert_creator("UC_no_evidence_test", "https://youtube.com/@noevidence", None)
    source = await repo.create_source(creator["id"], "espresso machines")

    await _seed_video_with_passages(
        creator["id"], "vidC", "Espresso Machine Review C",
        ["This espresso machine steams milk quickly and warms up in under a minute."],
        datetime(2021, 1, 1, tzinfo=timezone.utc),
    )

    result = await retrieve_passages(
        source["id"], "quantum chromodynamics and the strong nuclear force", top_k=6
    )

    assert result["evidence_state"] == "no_evidence_in_corpus"
    assert result["passages"] == []


async def test_search_creator_videos_aggregates_by_video(db_pool):
    creator = await repo.upsert_creator("UC_video_search_test", "https://youtube.com/@vidsearch", None)
    source = await repo.create_source(creator["id"], "espresso machines")

    await _seed_video_with_passages(
        creator["id"], "vidD", "Espresso Machine Review D",
        [
            "This espresso machine has a fast warm up time.",
            "Milk steaming on this machine is smooth and quick.",
        ],
        datetime(2020, 1, 1, tzinfo=timezone.utc),
    )
    await _seed_video_with_passages(
        creator["id"], "vidE", "Camera Review E",
        ["This camera has great autofocus and battery life."],
        datetime(2021, 1, 1, tzinfo=timezone.utc),
    )

    result = await search_videos(source["id"], "fast warm up milk steaming espresso", limit=10)

    assert result["evidence_state"] == "evidence_found"
    assert len(result["videos"]) >= 1
    top = result["videos"][0]
    assert top["matched_passage_count"] >= 1
    # the espresso video should outrank the unrelated camera video
    assert "Espresso" in top["title"]
