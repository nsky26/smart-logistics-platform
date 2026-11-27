"""Speech-to-Text service using Groq Whisper or OpenAI Whisper API with a local MOCK_STT toggle."""

from __future__ import annotations

import io
import logging
from typing import Optional

from app.config import get_settings

logger = logging.getLogger("agent1.stt")


async def transcribe_audio(
    audio_bytes: bytes,
    filename: str = "recording.m4a",
    preferred_language: str = "en",
) -> str:
    """Transcribe audio bytes to text using Groq Whisper, OpenAI Whisper, or local mock."""
    settings = get_settings()

    if settings.mock_stt or (not settings.groq_api_key and not settings.openai_api_key):
        logger.info("MOCK_STT active: returning simulated transcription for %s", filename)
        if preferred_language.startswith("te"):
            return "Rendu wooden tables Vijayawada ki repu pampali, Pedakakani workshop nundi."
        return "Need to send 2 wooden tables to Vijayawada by tomorrow from my Pedakakani workshop."

    from openai import AsyncOpenAI

    if settings.groq_api_key:
        client = AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url="https://api.groq.com/openai/v1",
        )
        model_name = settings.groq_whisper_model
    else:
        client = AsyncOpenAI(api_key=settings.openai_api_key)
        model_name = settings.whisper_model

    file_obj = io.BytesIO(audio_bytes)
    file_obj.name = filename

    lang_hint: Optional[str] = "te" if preferred_language == "te" else ("en" if preferred_language == "en" else None)
    kwargs = {"model": model_name, "file": file_obj}
    if lang_hint:
        kwargs["language"] = lang_hint

    resp = await client.audio.transcriptions.create(**kwargs)
    return resp.text
