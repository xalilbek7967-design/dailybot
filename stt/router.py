from __future__ import annotations
import asyncio
import logging
import time
from stt.base import BaseSTTProvider, STTResult
from stt.audio import convert_to_wav_pcm16

logger = logging.getLogger(__name__)

class STTRouter:
    def __init__(
        self,
        primary_provider: BaseSTTProvider,
        fallback_provider: BaseSTTProvider,
        primary_timeout_s: float = 8.0,
        circuit_cooldown_s: float = 60.0,
    ) -> None:
        self.primary = primary_provider
        self.fallback = fallback_provider
        self.timeout = primary_timeout_s
        self.circuit_cooldown_s = circuit_cooldown_s
        self._primary_circuit_open_until = 0.0

    async def transcribe_audio(
        self,
        raw_audio_bytes: bytes,
        language: str | None = None,
    ) -> STTResult:
        wav_bytes = await asyncio.to_thread(convert_to_wav_pcm16, raw_audio_bytes)
        now = time.monotonic()

        # 1. Primary engine (Faster-Whisper local)
        if now >= self._primary_circuit_open_until:
            try:
                res = await asyncio.wait_for(
                    self.primary.transcribe(wav_bytes, language),
                    timeout=self.timeout,
                )
                if res.text:
                    return res
                logger.warning("Primary STT returned empty transcript, switching to fallback")
            except Exception as exc:
                self._primary_circuit_open_until = now + self.circuit_cooldown_s
                logger.warning(
                    "Primary STT failed (%s: %s). Fallback activated (cooldown: %.0fs)",
                    type(exc).__name__, exc, self.circuit_cooldown_s,
                )
        else:
            logger.info("Primary STT is cooling down, using fallback directly.")

        # 2. Fallback engine (Google Speech / Vosk)
        try:
            return await asyncio.wait_for(
                self.fallback.transcribe(wav_bytes, language),
                timeout=6.0,
            )
        except Exception as exc:
            logger.error("All STT providers failed: %s", exc)
            return STTResult(text="", detected_language="", duration_s=0.0, provider="none")
