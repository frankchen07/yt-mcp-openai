from dataclasses import dataclass

from ytmcp.youtube.adapter import CaptionSegment

TARGET_WORDS = 220
MAX_WORDS = 320
OVERLAP_SEGMENTS = 2


@dataclass
class Chunk:
    chunk_index: int
    text: str
    start_seconds: float
    end_seconds: float
    token_count: int


def _word_count(text: str) -> int:
    return len(text.split())


def _build_chunk(segments: list[CaptionSegment], chunk_index: int) -> Chunk:
    text = " ".join(s.text for s in segments)
    return Chunk(
        chunk_index=chunk_index,
        text=text,
        start_seconds=segments[0].start_seconds,
        end_seconds=segments[-1].end_seconds,
        token_count=_word_count(text),
    )


def chunk_segments(segments: list[CaptionSegment]) -> list[Chunk]:
    """Group timestamped caption/whisper segments into passages, cutting only
    at segment boundaries (never mid-segment) with a small overlap carried
    into the next chunk so a claim spanning a boundary isn't lost."""
    if not segments:
        return []

    chunks: list[Chunk] = []
    start = 0
    n = len(segments)

    while start < n:
        end = start
        words = 0
        while end < n and (
            words == 0 or (words < TARGET_WORDS and words + _word_count(segments[end].text) <= MAX_WORDS)
        ):
            words += _word_count(segments[end].text)
            end += 1

        chunks.append(_build_chunk(segments[start:end], len(chunks)))

        if end >= n:
            break
        start = max(end - OVERLAP_SEGMENTS, start + 1)

    return chunks
