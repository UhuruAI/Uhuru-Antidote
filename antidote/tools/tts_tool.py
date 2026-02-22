"""Text-to-Speech (TTS) tool for Antidote.

Converts text to a voice note and sends it directly to Telegram.

Provider priority:
  1. ElevenLabs  — high-quality, requires ELEVENLABS_API_KEY secret
  2. pyttsx3     — fully offline fallback, no API key needed

The tool generates an OGG audio file and POSTs it to the Telegram
sendVoice API using the bot token from TELEGRAM_BOT_TOKEN.

Tools provided:
  speak  — convert text to a Telegram voice note

Config:
    {
      "tts": {
        "default_voice_id": "EXAVITQu4vr4xnSDxMaL",  // ElevenLabs voice ID
        "model": "eleven_turbo_v2"                      // ElevenLabs model
      }
    }
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from typing import Any

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

# Default ElevenLabs voice: "Rachel" (neutral, clear)
_DEFAULT_VOICE_ID = "EXAVITQu4vr4xnSDxMaL"
_DEFAULT_MODEL = "eleven_turbo_v2"
_ELEVENLABS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"


async def _tts_elevenlabs(
    text: str,
    api_key: str,
    voice_id: str,
    model: str,
) -> bytes | None:
    """Call ElevenLabs API and return raw MP3 bytes, or None on error."""
    try:
        import urllib.request
        import urllib.error
        import json as _json

        url = _ELEVENLABS_URL.format(voice_id=voice_id)
        payload = _json.dumps({
            "text": text,
            "model_id": model,
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        }).encode()

        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "xi-api-key": api_key,
                "Accept": "audio/mpeg",
            },
            method="POST",
        )

        loop = asyncio.get_running_loop()
        def _fetch() -> bytes:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()

        audio_bytes = await loop.run_in_executor(None, _fetch)
        return audio_bytes
    except Exception as exc:
        logger.warning("ElevenLabs TTS error: %s", exc)
        return None


async def _tts_pyttsx3(text: str) -> str | None:
    """Synthesize speech with pyttsx3 (offline). Returns path to WAV file or None."""
    try:
        import pyttsx3
        loop = asyncio.get_running_loop()

        def _synth() -> str:
            engine = pyttsx3.init()
            fd, path = tempfile.mkstemp(suffix=".wav", prefix="antidote_tts_")
            os.close(fd)
            engine.save_to_file(text, path)
            engine.runAndWait()
            return path

        path = await loop.run_in_executor(None, _synth)
        return path
    except Exception as exc:
        logger.warning("pyttsx3 TTS error: %s", exc)
        return None


async def _send_voice_to_telegram(
    chat_id: str,
    audio_path: str,
    bot_token: str,
    caption: str = "",
) -> bool:
    """POST an audio file to Telegram sendVoice endpoint. Returns True on success."""
    try:
        import urllib.request
        import urllib.error

        url = f"https://api.telegram.org/bot{bot_token}/sendVoice"
        boundary = "AntidoteTTSBoundary"

        with open(audio_path, "rb") as f:
            audio_data = f.read()

        # Build a minimal multipart/form-data body
        parts = []
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
            f"{chat_id}\r\n"
        )
        if caption:
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="caption"\r\n\r\n'
                f"{caption}\r\n"
            )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="voice"; filename="voice.ogg"\r\n'
            f"Content-Type: audio/ogg\r\n\r\n"
        )

        body = b"".join(p.encode() for p in parts) + audio_data + f"\r\n--{boundary}--\r\n".encode()

        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )

        loop = asyncio.get_running_loop()
        def _post():
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()

        await loop.run_in_executor(None, _post)
        return True
    except Exception as exc:
        logger.warning("Telegram sendVoice error: %s", exc)
        return False


class TextToSpeechTool(BaseTool):
    """Convert text to a voice note and send it to Telegram.

    Uses ElevenLabs if ELEVENLABS_API_KEY is set, otherwise falls back to
    pyttsx3 (offline). The voice note is sent directly to the user's Telegram
    chat without going through the normal response pipeline.
    """

    name = "speak"
    description = (
        "Convert a text message to a voice note and send it to the user on Telegram. "
        "Use this when the user asks you to 'respond in voice', 'say that out loud', "
        "or 'send a voice note'. The text should be natural speech — no markdown."
    )
    parameters = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "The text to convert to speech. Write it as natural spoken language.",
            },
            "chat_id": {
                "type": "string",
                "description": "Telegram chat_id to send the voice note to. Use the current conversation's chat_id.",
            },
        },
        "required": ["text", "chat_id"],
    }

    def __init__(self, config: Any) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        text = kwargs.get("text", "").strip()
        chat_id = str(kwargs.get("chat_id", "")).strip()

        if not text:
            return ToolResult(success=False, output="", error="text is required")
        if not chat_id:
            return ToolResult(success=False, output="", error="chat_id is required")

        bot_token = self._config.get_secret("TELEGRAM_BOT_TOKEN")
        if not bot_token:
            return ToolResult(
                success=False, output="",
                error="TELEGRAM_BOT_TOKEN not set — cannot send voice note",
            )

        # Retrieve TTS config
        tts_cfg = self._config.get("tts", {})
        if hasattr(tts_cfg, "to_dict"):
            tts_cfg = tts_cfg.to_dict()
        tts_cfg = tts_cfg or {}
        voice_id = tts_cfg.get("default_voice_id", _DEFAULT_VOICE_ID)
        model = tts_cfg.get("model", _DEFAULT_MODEL)

        audio_path: str | None = None
        provider_used = "none"

        # 1. Try ElevenLabs
        eleven_key = self._config.get_secret("ELEVENLABS_API_KEY")
        if eleven_key:
            audio_bytes = await _tts_elevenlabs(text, eleven_key, voice_id, model)
            if audio_bytes:
                fd, audio_path = tempfile.mkstemp(suffix=".ogg", prefix="antidote_tts_")
                os.close(fd)
                with open(audio_path, "wb") as f:
                    f.write(audio_bytes)
                provider_used = "elevenlabs"

        # 2. Fallback to pyttsx3
        if audio_path is None:
            audio_path = await _tts_pyttsx3(text)
            if audio_path:
                provider_used = "pyttsx3"

        if audio_path is None:
            return ToolResult(
                success=False, output="",
                error=(
                    "No TTS provider available. "
                    "Set ELEVENLABS_API_KEY for high-quality voice, "
                    "or install pyttsx3 for offline synthesis."
                ),
            )

        try:
            sent = await _send_voice_to_telegram(chat_id, audio_path, bot_token)
        finally:
            try:
                os.unlink(audio_path)
            except OSError:
                pass

        if sent:
            return ToolResult(
                success=True,
                output=f"Voice note sent via {provider_used} ({len(text)} characters).",
            )
        return ToolResult(
            success=False, output="",
            error="Failed to send voice note to Telegram.",
        )
