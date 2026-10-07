import subprocess

import numpy as np
from faster_whisper import WhisperModel

from ytmcp.config import settings
from ytmcp.youtube.adapter import CaptionSegment

_model: WhisperModel | None = None
_WHISPER_SAMPLE_RATE = 16000


def _get_model() -> WhisperModel:
    global _model
    if _model is None:
        _model = WhisperModel(settings.whisper_model_size, device="cpu", compute_type="int8")
    return _model


def _decode_to_pcm(path: str) -> np.ndarray:
    """Decode audio to mono 16kHz float32 PCM via the ffmpeg CLI, bypassing
    PyAV entirely — faster-whisper's bundled av version drifts out of sync
    with its own decode_audio() calling convention often enough that this
    is the more stable path."""
    proc = subprocess.run(
        [
            "ffmpeg", "-i", path, "-f", "s16le", "-ac", "1",
            "-ar", str(_WHISPER_SAMPLE_RATE), "-",
        ],
        capture_output=True,
        check=True,
    )
    pcm = np.frombuffer(proc.stdout, dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def transcribe_audio(path: str) -> tuple[list[CaptionSegment], str | None]:
    model = _get_model()
    audio = _decode_to_pcm(path)
    segments, info = model.transcribe(audio, vad_filter=True)
    result = [
        CaptionSegment(start_seconds=s.start, end_seconds=s.end, text=s.text.strip())
        for s in segments
        if s.text.strip()
    ]
    return result, info.language
