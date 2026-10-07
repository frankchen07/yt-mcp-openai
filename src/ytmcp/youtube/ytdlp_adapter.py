import json
import re
from datetime import datetime, timezone

import yt_dlp

from ytmcp.youtube.adapter import CaptionSegment, ChannelInfo, VideoDetails, VideoStub

_PREFERRED_LANGS = ("en", "en-US", "en-GB")


def _channel_url(channel_url_or_id: str) -> str:
    if channel_url_or_id.startswith("http"):
        return channel_url_or_id
    if re.match(r"^UC[\w-]{22}$", channel_url_or_id):
        return f"https://www.youtube.com/channel/{channel_url_or_id}"
    handle = channel_url_or_id if channel_url_or_id.startswith("@") else f"@{channel_url_or_id}"
    return f"https://www.youtube.com/{handle}"


def _parse_upload_date(upload_date: str | None) -> datetime | None:
    if not upload_date:
        return None
    return datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)


def _pick_caption_track(subtitles: dict, automatic_captions: dict) -> tuple[list, str] | None:
    """Prefer manual captions over auto-generated, English over other languages."""
    for source in (subtitles, automatic_captions):
        if not source:
            continue
        for lang in _PREFERRED_LANGS:
            if lang in source:
                return source[lang], lang
        for lang, formats in sorted(source.items()):
            return formats, lang
    return None


def _parse_json3_captions(raw: bytes) -> list[CaptionSegment]:
    data = json.loads(raw)
    segments: list[CaptionSegment] = []
    for event in data.get("events", []):
        segs = event.get("segs")
        if not segs:
            continue
        text = "".join(s.get("utf8", "") for s in segs).strip()
        if not text:
            continue
        start_ms = event.get("tStartMs", 0)
        duration_ms = event.get("dDurationMs", 0)
        segments.append(
            CaptionSegment(
                start_seconds=start_ms / 1000,
                end_seconds=(start_ms + duration_ms) / 1000,
                text=text,
            )
        )
    return segments


class YtDlpAdapter:
    def resolve_channel(self, channel_url_or_id: str) -> ChannelInfo:
        url = _channel_url(channel_url_or_id)
        opts = {
            "quiet": True,
            "skip_download": True,
            "extract_flat": "in_playlist",
            "playlist_items": "1",
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        return ChannelInfo(
            channel_id=info["channel_id"],
            channel_url=info.get("channel_url") or url,
            display_name=info.get("channel") or info.get("uploader"),
        )

    def list_videos(self, channel_id_or_url: str) -> list[VideoStub]:
        url = _channel_url(channel_id_or_url).rstrip("/")
        if not url.endswith("/videos"):
            url += "/videos"
        opts = {"quiet": True, "skip_download": True, "extract_flat": "in_playlist"}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        stubs = []
        for entry in info.get("entries") or []:
            # a bare channel URL can yield its tabs (Videos/Live/Shorts) as
            # entries instead of actual videos; real video entries are "url"
            if not entry or entry.get("_type") != "url" or not entry.get("id"):
                continue
            stubs.append(
                VideoStub(
                    youtube_video_id=entry["id"],
                    title=entry.get("title"),
                    url=entry.get("url") or f"https://www.youtube.com/watch?v={entry['id']}",
                )
            )
        return stubs

    def get_video_details(self, video_url: str) -> VideoDetails:
        opts = {"quiet": True, "skip_download": True}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(video_url, download=False)

            captions = None
            caption_language = None
            track = _pick_caption_track(
                info.get("subtitles") or {}, info.get("automatic_captions") or {}
            )
            if track:
                formats, lang = track
                json3 = next((f for f in formats if f.get("ext") == "json3"), None)
                if json3:
                    raw = ydl.urlopen(json3["url"]).read()
                    segments = _parse_json3_captions(raw)
                    if segments:
                        captions = segments
                        caption_language = lang

        return VideoDetails(
            title=info.get("title"),
            published_at=_parse_upload_date(info.get("upload_date")),
            duration_seconds=info.get("duration"),
            captions=captions,
            caption_language=caption_language,
        )

    def download_audio(self, video_url: str, dest_path: str) -> str:
        opts = {
            "quiet": True,
            "format": "bestaudio/best",
            "outtmpl": dest_path + ".%(ext)s",
            "noplaylist": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(video_url, download=True)
            downloads = info.get("requested_downloads") or []
            if downloads:
                return downloads[0]["filepath"]
            return dest_path + "." + info.get("ext", "m4a")
