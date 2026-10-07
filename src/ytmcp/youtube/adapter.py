from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class ChannelInfo:
    channel_id: str
    channel_url: str
    display_name: str | None


@dataclass
class VideoStub:
    youtube_video_id: str
    title: str | None
    url: str


@dataclass
class CaptionSegment:
    start_seconds: float
    end_seconds: float
    text: str


@dataclass
class VideoDetails:
    title: str | None
    published_at: datetime | None
    duration_seconds: int | None
    captions: list[CaptionSegment] | None
    caption_language: str | None


class YoutubeAdapter(Protocol):
    """Isolation boundary around whatever tool talks to YouTube (yt-dlp today).
    Keeping this as the only surface the rest of the app depends on means a
    broken/changed extractor is a one-file fix, per the PRD's own risk note."""

    def resolve_channel(self, channel_url_or_id: str) -> ChannelInfo: ...

    def list_videos(self, channel_id_or_url: str) -> list[VideoStub]: ...

    def get_video_details(self, video_url: str) -> VideoDetails: ...

    def download_audio(self, video_url: str, dest_path: str) -> str: ...
