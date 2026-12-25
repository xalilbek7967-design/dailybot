from __future__ import annotations
import asyncio
import io
import time
import speech_recognition as sr
from stt.base import BaseSTTProvider, STTResult

class GoogleSTTFallbackProvider(BaseSTTProvider):
    """Free, tokenless STT fallback provider using Google Web Speech API."""

    def __init__(self, timeout_s: float = 7.0) -> None:
        self.timeout_s = timeout_s
        self.recognizer = sr.Recognizer()
        self.recognizer.operation_timeout = timeout_s

    def _sync_recognize(self, wav_bytes: bytes, target_lang: str) -> str:
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio_data = self.recognizer.record(source)

        lang_code = "uz-UZ"
        if target_lang == "ru":
            lang_code = "ru-RU"
        elif target_lang == "en":
            lang_code = "en-US"

        for code in (lang_code, "uz-UZ", "ru-RU"):
            try:
                res = self.recognizer.recognize_google(audio_data, language=code).strip()
                if res:
                    return res
            except (sr.UnknownValueError, sr.RequestError, Exception):
                continue
        return ""

    async def transcribe(self, wav_bytes: bytes, language: str | None = None) -> STTResult:
        t0 = time.perf_counter()
        target_lang = language or "uz"
        text = await asyncio.to_thread(self._sync_recognize, wav_bytes, target_lang)
        elapsed = time.perf_counter() - t0
        return STTResult(
            text=text,
            detected_language=target_lang,
            duration_s=elapsed,
            provider="google-speech-fallback",
        )

    async def is_healthy(self) -> bool:
        return True
