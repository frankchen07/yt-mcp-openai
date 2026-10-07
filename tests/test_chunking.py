from ytmcp.ingestion.chunking import MAX_WORDS, TARGET_WORDS, chunk_segments
from ytmcp.youtube.adapter import CaptionSegment


def _seg(i: int, words: int = 10) -> CaptionSegment:
    text = " ".join(f"word{i}_{j}" for j in range(words))
    return CaptionSegment(start_seconds=float(i * 5), end_seconds=float(i * 5 + 4), text=text)


def test_small_transcript_becomes_one_chunk():
    segments = [_seg(0, 5), _seg(1, 5), _seg(2, 5)]
    chunks = chunk_segments(segments)
    assert len(chunks) == 1
    assert chunks[0].start_seconds == segments[0].start_seconds
    assert chunks[0].end_seconds == segments[-1].end_seconds


def test_chunks_never_exceed_max_words_for_multi_segment_chunks():
    segments = [_seg(i, 10) for i in range(50)]
    chunks = chunk_segments(segments)
    assert len(chunks) > 1
    for c in chunks:
        # a lone oversized segment is allowed through alone; anything else respects the cap
        assert c.token_count <= MAX_WORDS or c.text.count(" ") < 10


def test_chunks_cut_only_at_segment_boundaries():
    segments = [_seg(i, 30) for i in range(20)]
    chunks = chunk_segments(segments)
    all_text = " ".join(s.text for s in segments)
    for c in chunks:
        assert c.text in all_text


def test_consecutive_chunks_overlap():
    segments = [_seg(i, 40) for i in range(10)]
    chunks = chunk_segments(segments)
    assert len(chunks) >= 2
    # the start of chunk N+1 should reuse some tail text from chunk N (overlap)
    assert chunks[0].text.split()[-5:] == chunks[1].text.split()[: len(chunks[0].text.split()[-5:])] \
        or any(w in chunks[1].text for w in chunks[0].text.split()[-5:])


def test_empty_input_returns_no_chunks():
    assert chunk_segments([]) == []


def test_target_words_heuristic_produces_reasonable_chunk_sizes():
    segments = [_seg(i, 20) for i in range(30)]
    chunks = chunk_segments(segments)
    for c in chunks[:-1]:
        assert c.token_count >= TARGET_WORDS * 0.5
