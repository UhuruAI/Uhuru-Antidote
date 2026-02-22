"""Whisper voice transcription tool for Antidote.

Wraps openai-whisper (local, free, no API key) to transcribe audio files.
Telegram voice messages arrive as .ogg files — this module handles them.

The standalone `transcribe_audio()` function is used directly by the
Telegram channel. The `TranscribeAudioTool` exposes transcription to the
LLM as an explicit tool (useful for documents or uploaded audio files).

Config options (under `whisper` key in config.json):
    model:  "tiny" | "base" | "small" | "medium" | "large"  (default: "base")
    device: "cpu" | "cuda"                                    (default: "cpu")

Model sizes (English accuracy tradeoff):
    tiny   ~39MB  — fastest, lowest accuracy
    base   ~74MB  — good balance for most voice messages  ← default
    small  ~244MB — better for accented speech
    medium ~769MB — near-human accuracy
    large  ~1.5GB — best quality, slow on CPU
"""

from __future__ import annotations

import logging
import os
import tempfile

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

# Module-level model cache so we only load once per process
_whisper_model = None
_whisper_model_name: str | None = None


def _get_model(model_name: str = "base", device: str = "cpu"):
    """Load and cache the Whisper model."""
    global _whisper_model, _whisper_model_name

    if _whisper_model is not None and _whisper_model_name == model_name:
        return _whisper_model

    try:
        import whisper  # openai-whisper
    except ImportError:
        logger.warning(
            "openai-whisper not installed — voice transcription disabled. "
            "Install it with: pip install openai-whisper"
        )
        return None

    logger.info("Loading Whisper model '%s' on %s ...", model_name, device)
    _whisper_model = whisper.load_model(model_name, device=device)
    _whisper_model_name = model_name
    logger.info("Whisper model loaded.")
    return _whisper_model


def transcribe_audio(path: str, model_name: str = "base", device: str = "cpu") -> str | None:
    """Transcribe an audio file to text.

    Args:
        path:       Path to audio file (OGG, MP3, WAV, FLAC, M4A, etc.).
        model_name: Whisper model size (tiny/base/small/medium/large).
        device:     "cpu" or "cuda".

    Returns:
        Transcribed text string, or None if transcription failed.
    """
    if not os.path.exists(path):
        logger.warning("Whisper: audio file not found: %s", path)
        return None

    model = _get_model(model_name, device)
    if model is None:
        return None

    try:
        result = model.transcribe(path, fp16=False)
        text = result.get("text", "").strip()
        if text:
            logger.info("Whisper transcribed %s chars from %s", len(text), os.path.basename(path))
            return text
        logger.warning("Whisper returned empty transcription for %s", path)
        return None
    except Exception as exc:
        logger.error("Whisper transcription failed for %s: %s", path, exc)
        return None


class TranscribeAudioTool(BaseTool):
    """LLM-callable tool to transcribe an audio file to text.

    Primarily useful when the user uploads an audio document (MP3, WAV, etc.)
    rather than a voice message — voice messages are auto-transcribed by
    the Telegram channel before reaching the agent.
    """

    name = "transcribe_audio"
    description = (
        "Transcribe an audio file (OGG, MP3, WAV, FLAC, M4A) to text using Whisper. "
        "Provide the full path to the audio file. "
        "Useful for uploaded audio documents or recorded meetings."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Absolute path to the audio file to transcribe.",
            },
            "model": {
                "type": "string",
                "description": "Whisper model size: tiny, base, small, medium, or large. Default: base.",
                "enum": ["tiny", "base", "small", "medium", "large"],
                "default": "base",
            },
        },
        "required": ["path"],
    }

    def __init__(self, model_name: str = "base", device: str = "cpu") -> None:
        self._model_name = model_name
        self._device = device

    async def execute(self, **kwargs) -> ToolResult:
        path = kwargs.get("path", "").strip()
        model = kwargs.get("model", self._model_name)

        if not path:
            return ToolResult(success=False, output="", error="path is required")
        if not os.path.exists(path):
            return ToolResult(success=False, output="", error=f"File not found: {path}")

        try:
            text = transcribe_audio(path, model_name=model, device=self._device)
            if text:
                return ToolResult(
                    success=True,
                    output=f"Transcription of '{os.path.basename(path)}':\n\n{text}",
                )
            return ToolResult(
                success=False,
                output="",
                error=(
                    "Transcription returned empty result. "
                    "The audio may be silent or in an unsupported format."
                ),
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=str(exc))
