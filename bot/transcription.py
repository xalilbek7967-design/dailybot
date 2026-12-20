from __future__ import annotations

import asyncio
import base64
import logging
import os
import wave
from io import BytesIO

import aiohttp
from aiogram import Bot

logger = logging.getLogger(__name__)

# Tried in order: if one is overloaded (503) or slow, the next one answers.
_DEFAULT_GEMINI_MODELS = ("gemini-3-flash-preview", "gemini-3.5-flash", "gemini-3.1-flash-lite")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def gemini_models() -> list[str]:
    """GEMINI_MODEL from .env (comma-separated allowed) first, then the defaults."""
    custom = [m.strip() for m in os.getenv("GEMINI_MODEL", "").split(",") if m.strip()]
    return list(dict.fromkeys(custom + list(_DEFAULT_GEMINI_MODELS)))


async def gemini_generate(payload: dict, api_key: str, timeout_s: float = 25) -> str:
    """POST to Gemini, falling back through the model list; returns the answer text or ''."""
    for model in gemini_models():
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout_s)) as session:
                async with session.post(
                    GEMINI_URL.format(model=model), json=payload, headers={"x-goog-api-key": api_key}
                ) as resp:
                    if resp.status != 200:
                        logger.warning("Gemini %s: HTTP %s, keyingi modelga o'tiladi", model, resp.status)
                        continue
                    data = await resp.json()
        except Exception as exc:
            logger.warning("Gemini %s javob bermadi (%s), keyingi modelga o'tiladi", model, type(exc).__name__)
            continue
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts).strip()
        if text:
            return text
    return ""


def _decode_audio_to_wav_bytes(audio_bytes: bytes) -> bytes:
    """Decode OGG/MP3/M4A bytes into 16kHz mono 16-bit PCM WAV bytes using PyAV."""
    import av

    in_buf = BytesIO(audio_bytes)
    pcm_chunks: list[bytes] = []
    with av.open(in_buf) as container:
        audio_stream = next(s for s in container.streams if s.type == "audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(audio_stream):
            for resampled in resampler.resample(frame):
                pcm_chunks.append(bytes(resampled.planes[0]))
        for resampled in resampler.resample(None):
            pcm_chunks.append(bytes(resampled.planes[0]))

    wav_buf = BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"".join(pcm_chunks))
    return wav_buf.getvalue()


def _google_stt_sync(audio_bytes: bytes) -> str:
    """Free speech-to-text using PyAV + SpeechRecognition (Google Web Speech, uz-UZ)."""
    import speech_recognition as sr

    wav_bytes = _decode_audio_to_wav_bytes(audio_bytes)
    recognizer = sr.Recognizer()
    with sr.AudioFile(BytesIO(wav_bytes)) as source:
        audio_data = recognizer.record(source)

    for lang in ("uz-UZ", "ru-RU"):
        try:
            text = recognizer.recognize_google(audio_data, language=lang)
            if text and text.strip():
                return text.strip()
        except sr.UnknownValueError:
            continue
        except Exception as exc:
            logger.warning("Google STT (%s) xatosi: %s", lang, exc)
            break
    return ""


async def _gemini_stt(
    audio_bytes: bytes,
    api_key: str,
    mime_type: str = "audio/ogg",
) -> str:
    """Transcribe Uzbek audio accurately (including personal names) via Gemini REST API."""
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Ushbu ovozli xabarni faqat o'zbek tilida (lotin alifbosida) "
                            "aynan eshitilganidek matnga yozib ber. O'zbekcha shaxsiy ismlar "
                            "(masalan: Mirjalol, Sardor, Anvar, Jasur, Aziz va h.k.), sonlar va "
                            "soat/pul birliklarini aniq saqla. Izoh qo'shma, faqat transkripsiyani yoz."
                        )
                    },
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {"temperature": 0.0},
    }
    return await gemini_generate(payload, api_key)


async def _whisper_api_stt(
    audio_bytes: bytes,
    api_key: str,
    filename: str,
) -> str:
    form = aiohttp.FormData()
    form.add_field("file", audio_bytes, filename=filename, content_type="audio/ogg")
    form.add_field("model", "whisper-1")
    form.add_field("language", "uz")
    form.add_field(
        "prompt",
        "O'zbekcha ismlar va moliya: Mirjalol, Sardor, Anvar, kirim, chiqim, mln, ming, so'm.",
    )

    timeout = aiohttp.ClientTimeout(total=30)
    headers = {"Authorization": f"Bearer {api_key}"}
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers=headers,
            data=form,
        ) as resp:
            if resp.status != 200:
                logger.warning("Whisper transcription failed with HTTP %s", resp.status)
                return ""
            payload = await resp.json()
            return str(payload.get("text", "")).strip()


async def transcribe_telegram_audio(
    bot: Bot,
    file_id: str,
    api_key: str | None = None,
    filename: str = "voice.ogg",
    gemini_api_key: str | None = None,
) -> str:
    """Transcribe Telegram voice/audio using Gemini/Whisper (if keys set) or free Google STT."""
    if not file_id:
        return ""
    try:
        audio_bytes = await download_telegram_file(bot, file_id)
    except Exception as exc:
        logger.warning("Ovozli faylni yuklab bo'lmadi: %s", exc)
        return ""
    if not audio_bytes:
        return ""
    return await transcribe_audio_bytes(audio_bytes, filename, api_key, gemini_api_key)


async def download_telegram_file(bot: Bot, file_id: str) -> bytes:
    tg_file = await bot.get_file(file_id)
    if not tg_file.file_path:
        return b""
    buffer = BytesIO()
    await bot.download_file(tg_file.file_path, destination=buffer)
    return buffer.getvalue()


async def transcribe_audio_bytes(
    audio_bytes: bytes,
    filename: str = "voice.ogg",
    api_key: str | None = None,
    gemini_api_key: str | None = None,
) -> str:
    """Gemini -> Whisper -> free Google STT, first one that returns text wins."""
    try:
        if gemini_api_key:
            mime = "audio/mpeg" if filename.endswith(".mp3") else "audio/ogg"
            text = await _gemini_stt(audio_bytes, gemini_api_key, mime_type=mime)
            if text:
                return text

        if api_key:
            text = await _whisper_api_stt(audio_bytes, api_key, filename)
            if text:
                return text

        return await asyncio.to_thread(_google_stt_sync, audio_bytes)
    except Exception as exc:
        logger.warning("Voice transcription skipped due to error: %s", exc)
        return ""
