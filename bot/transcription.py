from __future__ import annotations

import asyncio
import base64
import logging
import os
import time
import wave
from io import BytesIO

import aiohttp
from aiogram import Bot

logger = logging.getLogger(__name__)

# Tried in order: latency-optimized Flash-Lite first, then stronger fallbacks if needed.
_DEFAULT_GEMINI_MODELS = ("gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-3.5-flash")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Shared aiohttp session (avoids TCP+TLS handshake on every API request)
_http_session: aiohttp.ClientSession | None = None
_http_loop: asyncio.AbstractEventLoop | None = None

# Temporary cooldown per Gemini model: model_name -> monotonic timestamp when retry is allowed
_model_cooldown_until: dict[str, float] = {}
_COOLDOWN_NOT_FOUND_S = 600.0   # 404 / invalid model
_COOLDOWN_TRANSIENT_S = 60.0    # 429 / 5xx / timeout / network error


async def _get_http_session() -> aiohttp.ClientSession:
    global _http_session, _http_loop
    loop = asyncio.get_running_loop()
    if _http_session is None or _http_session.closed or _http_loop is not loop:
        connector = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300)
        _http_session = aiohttp.ClientSession(connector=connector)
        _http_loop = loop
    return _http_session


async def close_http_session() -> None:
    """Close the shared aiohttp session on graceful shutdown."""
    global _http_session, _http_loop
    if _http_session is not None and not _http_session.closed:
        await _http_session.close()
    _http_session = None
    _http_loop = None


def _active_gemini_models() -> list[str]:
    models = gemini_models()
    now = time.monotonic()
    available = [m for m in models if _model_cooldown_until.get(m, 0.0) <= now]
    # Never permanently lock out: if all models are cooling down, try them in order anyway
    return available or models


def audio_mime_type(filename: str) -> str:
    low = filename.lower()
    if low.endswith(".mp3"):
        return "audio/mpeg"
    if low.endswith(".m4a"):
        return "audio/mp4"
    if low.endswith(".wav"):
        return "audio/wav"
    return "audio/ogg"


def gemini_models() -> list[str]:
    """GEMINI_MODEL from .env (comma-separated allowed) first, then the defaults."""
    custom = [m.strip() for m in os.getenv("GEMINI_MODEL", "").split(",") if m.strip()]
    return list(dict.fromkeys(custom + list(_DEFAULT_GEMINI_MODELS)))


async def gemini_generate(
    payload: dict,
    api_key: str,
    timeout_s: float = 12.0,
    total_timeout_s: float = 25.0,
) -> str:
    """POST to Gemini with pooled HTTP, model cooldown, and bounded total latency."""
    session = await _get_http_session()
    started = time.monotonic()
    deadline = started + total_timeout_s
    headers = {"x-goog-api-key": api_key}

    for model in _active_gemini_models():
        remaining = deadline - time.monotonic()
        if remaining <= 0.5:
            logger.warning(
                "Gemini umumiy vaqt limiti (%.1fs) tugadi, qolgan modellar o'tkazib yuborildi",
                total_timeout_s,
            )
            break

        attempt_timeout = min(timeout_s, remaining)
        req_timeout = aiohttp.ClientTimeout(
            total=attempt_timeout,
            connect=min(5.0, attempt_timeout),
        )
        t0 = time.perf_counter()
        try:
            async with session.post(
                GEMINI_URL.format(model=model),
                json=payload,
                headers=headers,
                timeout=req_timeout,
            ) as resp:
                elapsed_ms = (time.perf_counter() - t0) * 1000
                if resp.status != 200:
                    body = (await resp.text())[:200].replace("\n", " ")
                    cooldown = _COOLDOWN_NOT_FOUND_S if resp.status == 404 else _COOLDOWN_TRANSIENT_S
                    _model_cooldown_until[model] = time.monotonic() + cooldown
                    logger.warning(
                        "Gemini %s HTTP %s (%.0f ms, cooldown %.0fs): %s",
                        model,
                        resp.status,
                        elapsed_ms,
                        cooldown,
                        body,
                    )
                    continue
                data = await resp.json()
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000
            _model_cooldown_until[model] = time.monotonic() + _COOLDOWN_TRANSIENT_S
            logger.warning(
                "Gemini %s xatosi (%.0f ms, cooldown %.0fs): %s: %s",
                model,
                elapsed_ms,
                _COOLDOWN_TRANSIENT_S,
                type(exc).__name__,
                exc,
            )
            continue

        _model_cooldown_until.pop(model, None)
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts).strip()
        if text:
            logger.info("Gemini %s OK (%.0f ms, %d belgi)", model, elapsed_ms, len(text))
            return text
        logger.warning("Gemini %s bo'sh javob qaytardi (%.0f ms)", model, elapsed_ms)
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
    recognizer.operation_timeout = 10
    with sr.AudioFile(BytesIO(wav_bytes)) as source:
        audio_data = recognizer.record(source)

    for lang in ("uz-UZ", "ru-RU"):
        t0 = time.perf_counter()
        try:
            text = recognizer.recognize_google(audio_data, language=lang)
            if text and text.strip():
                logger.info("Google STT (%s) OK (%.0f ms)", lang, (time.perf_counter() - t0) * 1000)
                return text.strip()
        except sr.UnknownValueError:
            continue
        except Exception as exc:
            logger.warning("Google STT (%s) xatosi (%.0f ms): %s", lang, (time.perf_counter() - t0) * 1000, exc)
            break
    return ""


async def _gemini_stt(
    audio_bytes: bytes,
    api_key: str,
    mime_type: str = "audio/ogg",
    timeout_s: float = 12.0,
    total_timeout_s: float = 25.0,
) -> str:
    """Transcribe Uzbek audio accurately (including personal names) via Gemini REST API."""
    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": (
                            "Ushbu ovozli xabarni eshitilgan tilida (o'zbek lotin/kirill, rus yoki "
                            "aralash o'zbek-rus) aynan eshitilganidek matnga yozib ber. Shaxsiy ismlar "
                            "(masalan: Mirjalol, Sardor, Anvar, Анвар, Саша va h.k.), sonlar va "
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
    return await gemini_generate(
        payload,
        api_key,
        timeout_s=timeout_s,
        total_timeout_s=total_timeout_s,
    )


async def _whisper_api_stt(
    audio_bytes: bytes,
    api_key: str,
    filename: str,
) -> str:
    form = aiohttp.FormData()
    form.add_field("file", audio_bytes, filename=filename, content_type=audio_mime_type(filename))
    form.add_field("model", "whisper-1")
    form.add_field(
        "prompt",
        "O'zbekcha va ruscha ismlar/moliya: Mirjalol, Sardor, Анвар, kirim, chiqim, mln, ming, so'm, "
        "доход, расход, зарплата, такси, обед, тыс, млн, сум.",
    )

    session = await _get_http_session()
    timeout = aiohttp.ClientTimeout(total=20, connect=5)
    headers = {"Authorization": f"Bearer {api_key}"}
    t0 = time.perf_counter()
    async with session.post(
        "https://api.openai.com/v1/audio/transcriptions",
        headers=headers,
        data=form,
        timeout=timeout,
    ) as resp:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        if resp.status != 200:
            logger.warning("Whisper HTTP %s (%.0f ms)", resp.status, elapsed_ms)
            return ""
        payload = await resp.json()
        logger.info("Whisper OK (%.0f ms)", elapsed_ms)
        return str(payload.get("text", "")).strip()


async def transcribe_telegram_audio(
    bot: Bot,
    file_id: str,
    api_key: str | None = None,
    filename: str = "voice.ogg",
    gemini_api_key: str | None = None,
    gemini_timeout_s: float = 12.0,
    gemini_total_timeout_s: float = 25.0,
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
    return await transcribe_audio_bytes(
        audio_bytes,
        filename,
        api_key,
        gemini_api_key,
        gemini_timeout_s=gemini_timeout_s,
        gemini_total_timeout_s=gemini_total_timeout_s,
    )


async def download_telegram_file(bot: Bot, file_id: str) -> bytes:
    t0 = time.perf_counter()
    tg_file = await bot.get_file(file_id)
    if not tg_file.file_path:
        return b""
    buffer = BytesIO()
    await bot.download_file(tg_file.file_path, destination=buffer)
    data = buffer.getvalue()
    logger.debug("Telegram fayl yuklandi: %d bayt (%.0f ms)", len(data), (time.perf_counter() - t0) * 1000)
    return data


async def transcribe_audio_bytes(
    audio_bytes: bytes,
    filename: str = "voice.ogg",
    api_key: str | None = None,
    gemini_api_key: str | None = None,
    gemini_timeout_s: float = 12.0,
    gemini_total_timeout_s: float = 25.0,
) -> str:
    """Gemini -> Whisper -> free Google STT, first one that returns text wins."""
    try:
        if gemini_api_key:
            text = await _gemini_stt(
                audio_bytes,
                gemini_api_key,
                mime_type=audio_mime_type(filename),
                timeout_s=gemini_timeout_s,
                total_timeout_s=gemini_total_timeout_s,
            )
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
