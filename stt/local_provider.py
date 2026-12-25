from __future__ import annotations
import asyncio
import io
import time
from stt.base import BaseSTTProvider, STTResult

class LocalFasterWhisperProvider(BaseSTTProvider):
    """Local offline STT engine using faster-whisper (CTranslate2)."""

    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 4,
    ) -> None:
        try:
            from faster_whisper import WhisperModel
            self.model = WhisperModel(
                model_size_or_path=model_size,
                device=device,
                compute_type=compute_type,
                cpu_threads=cpu_threads,
            )
        except Exception:
            self.model = None

    def _sync_transcribe(self, wav_bytes: bytes, language: str | None = None) -> tuple[str, str]:
        if self.model is None:
            return "", ""
        audio_stream = io.BytesIO(wav_bytes)
        segments, info = self.model.transcribe(
            audio_stream,
            beam_size=1,
            language=language,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500),
        )
        full_text = " ".join(seg.text.strip() for seg in segments).strip()
        return full_text, getattr(info, "language", language or "")

    async def transcribe(self, wav_bytes: bytes, language: str | None = None) -> STTResult:
        t0 = time.perf_counter()
        text, detected_lang = await asyncio.to_thread(self._sync_transcribe, wav_bytes, language)
        elapsed = time.perf_counter() - t0
        return STTResult(
            text=text,
            detected_language=detected_lang,
            duration_s=elapsed,
            provider="faster-whisper",
        )

    async def is_healthy(self) -> bool:
        return self.model is not None
