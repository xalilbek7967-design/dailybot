from __future__ import annotations
import html
import logging
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from arq.connections import RedisSettings

import os
from bot.config import load_config
from bot.i18n import i18n, adapt_script_to_user_lang
from stt.local_provider import LocalFasterWhisperProvider
from stt.fallback_provider import GoogleSTTFallbackProvider
from stt.router import STTRouter

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

config = load_config()
bot = Bot(token=config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

# Load models once at worker startup
primary = LocalFasterWhisperProvider(
    model_size=os.getenv("WHISPER_MODEL_SIZE", "base"),
    device=os.getenv("WHISPER_DEVICE", "cpu"),
    compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
    cpu_threads=int(os.getenv("WHISPER_THREADS", "4")),
)
fallback = GoogleSTTFallbackProvider(timeout_s=7.0)
stt_router = STTRouter(primary_provider=primary, fallback_provider=fallback, primary_timeout_s=8.0)

async def startup(ctx: dict) -> None:
    logger.info("ARQ STT Worker started.")
    ctx["stt_router"] = stt_router
    ctx["bot"] = bot

async def shutdown(ctx: dict) -> None:
    await bot.session.close()

async def process_voice_task(
    ctx: dict,
    chat_id: int,
    status_msg_id: int,
    file_bytes: bytes,
    user_lang: str,
) -> str:
    router: STTRouter = ctx["stt_router"]
    tg_bot: Bot = ctx["bot"]

    target_audio_lang = "uz" if user_lang.startswith("uz") else user_lang
    result = await router.transcribe_audio(file_bytes, language=target_audio_lang)

    final_text = adapt_script_to_user_lang(result.text, user_lang)

    if final_text:
        # Message is sent with parse_mode=HTML: a transcript containing "<" or "&" must not break it
        ready_caption = i18n.get("voice_ready", lang=user_lang, text=html.escape(final_text))
        try:
            await tg_bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=ready_caption,
            )
        except Exception as exc:
            logger.warning("Failed to edit status message %s: %s", status_msg_id, exc)
    else:
        try:
            await tg_bot.edit_message_text(
                chat_id=chat_id,
                message_id=status_msg_id,
                text=i18n.get("voice_error", lang=user_lang),
            )
        except Exception:
            pass

    return final_text

class WorkerSettings:
    functions = [process_voice_task]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    max_jobs = int(os.getenv("MAX_CONCURRENT_JOBS", "16"))
    job_timeout = 40
