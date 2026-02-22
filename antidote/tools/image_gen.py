"""Image generation tool for Antidote.

Generates images using DALL-E 3 (via OpenAI API or OpenRouter) or
Google Gemini Imagen, then sends the result directly to Telegram as a photo.

Provider selection:
  1. OpenRouter  — if OPENROUTER_API_KEY is set (uses openai/dall-e-3)
  2. OpenAI      — if OPENAI_API_KEY is set (direct DALL-E 3)
  3. Antigravity — if ANTIGRAVITY_ACCESS_TOKEN is set (Gemini via Code Assist)

Tools provided:
  generate_image  — create an image from a text prompt and send it to Telegram

Dependencies:
    pip install openai   (for DALL-E 3; optional — falls back to urllib)
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from typing import Any

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

_OPENAI_IMAGE_URL = "https://api.openai.com/v1/images/generations"
_OPENROUTER_IMAGE_URL = "https://openrouter.ai/api/v1/images/generations"


async def _generate_dalle(
    prompt: str,
    api_key: str,
    base_url: str,
    size: str = "1024x1024",
    quality: str = "standard",
) -> str | None:
    """Call DALL-E 3 image generation API. Returns image URL or None."""
    try:
        import json as _json
        import urllib.request
        import urllib.error

        payload = _json.dumps({
            "model": "dall-e-3",
            "prompt": prompt,
            "n": 1,
            "size": size,
            "quality": quality,
            "response_format": "url",
        }).encode()

        req = urllib.request.Request(
            base_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )

        loop = asyncio.get_running_loop()

        def _fetch() -> str:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = _json.loads(resp.read())
            return data["data"][0]["url"]

        url = await loop.run_in_executor(None, _fetch)
        return url
    except Exception as exc:
        logger.warning("DALL-E generation error: %s", exc)
        return None


async def _download_image(url: str) -> str | None:
    """Download an image URL and return the path to a temp file."""
    try:
        import urllib.request

        suffix = ".png" if ".png" in url else ".jpg"
        fd, path = tempfile.mkstemp(suffix=suffix, prefix="antidote_img_")
        os.close(fd)

        loop = asyncio.get_running_loop()

        def _dl():
            urllib.request.urlretrieve(url, path)

        await loop.run_in_executor(None, _dl)
        return path
    except Exception as exc:
        logger.warning("Image download error: %s", exc)
        return None


async def _send_photo_to_telegram(
    chat_id: str,
    image_path: str,
    bot_token: str,
    caption: str = "",
) -> bool:
    """POST an image file to Telegram sendPhoto endpoint. Returns True on success."""
    try:
        import urllib.request
        import urllib.error

        url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
        boundary = "AntidoteImageBoundary"

        with open(image_path, "rb") as f:
            img_data = f.read()

        # Determine content type
        content_type = "image/png" if image_path.endswith(".png") else "image/jpeg"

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
                f"{caption[:1024]}\r\n"
            )
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="photo"; filename="image.png"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        )

        body = b"".join(p.encode() for p in parts) + img_data + f"\r\n--{boundary}--\r\n".encode()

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
        logger.warning("Telegram sendPhoto error: %s", exc)
        return False


class GenerateImageTool(BaseTool):
    """Generate an image from a text prompt and send it to Telegram.

    Uses DALL-E 3 via OpenRouter (if OPENROUTER_API_KEY is set) or OpenAI
    directly (if OPENAI_API_KEY is set). The generated image is sent to the
    user's Telegram chat as a photo.
    """

    name = "generate_image"
    description = (
        "Generate an image from a text description and send it to the user on Telegram. "
        "Uses DALL-E 3 for high-quality image generation. "
        "Examples: 'a sunset over the London skyline', 'a minimalist logo for a tech startup', "
        "'portrait of a golden retriever wearing a business suit'."
    )
    parameters = {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": (
                    "Detailed description of the image to generate. "
                    "Be specific: include style, lighting, mood, subject details."
                ),
            },
            "chat_id": {
                "type": "string",
                "description": "Telegram chat_id to send the image to.",
            },
            "size": {
                "type": "string",
                "description": "Image dimensions: '1024x1024' (square), '1792x1024' (landscape), '1024x1792' (portrait).",
                "enum": ["1024x1024", "1792x1024", "1024x1792"],
                "default": "1024x1024",
            },
            "quality": {
                "type": "string",
                "description": "'standard' (faster, cheaper) or 'hd' (sharper, more detail).",
                "enum": ["standard", "hd"],
                "default": "standard",
            },
        },
        "required": ["prompt", "chat_id"],
    }

    def __init__(self, config: Any) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        prompt = kwargs.get("prompt", "").strip()
        chat_id = str(kwargs.get("chat_id", "")).strip()
        size = kwargs.get("size", "1024x1024")
        quality = kwargs.get("quality", "standard")

        if not prompt:
            return ToolResult(success=False, output="", error="prompt is required")
        if not chat_id:
            return ToolResult(success=False, output="", error="chat_id is required")

        bot_token = self._config.get_secret("TELEGRAM_BOT_TOKEN")
        if not bot_token:
            return ToolResult(
                success=False, output="",
                error="TELEGRAM_BOT_TOKEN not set — cannot send image to Telegram",
            )

        # Pick image generation provider
        image_url: str | None = None
        provider_used = "none"

        openrouter_key = self._config.get_secret("OPENROUTER_API_KEY")
        openai_key = self._config.get_secret("OPENAI_API_KEY")

        if openrouter_key:
            image_url = await _generate_dalle(
                prompt, openrouter_key, _OPENROUTER_IMAGE_URL, size, quality
            )
            if image_url:
                provider_used = "openrouter/dall-e-3"

        if image_url is None and openai_key:
            image_url = await _generate_dalle(
                prompt, openai_key, _OPENAI_IMAGE_URL, size, quality
            )
            if image_url:
                provider_used = "openai/dall-e-3"

        if image_url is None:
            return ToolResult(
                success=False, output="",
                error=(
                    "No image generation provider configured. "
                    "Set OPENROUTER_API_KEY or OPENAI_API_KEY to enable DALL-E 3."
                ),
            )

        # Download the image
        img_path = await _download_image(image_url)
        if img_path is None:
            return ToolResult(
                success=False, output="",
                error="Image was generated but could not be downloaded.",
            )

        # Send to Telegram
        try:
            caption = f"🎨 {prompt[:200]}" if len(prompt) <= 200 else f"🎨 {prompt[:197]}…"
            sent = await _send_photo_to_telegram(chat_id, img_path, bot_token, caption=caption)
        finally:
            try:
                os.unlink(img_path)
            except OSError:
                pass

        if sent:
            return ToolResult(
                success=True,
                output=f"Image generated and sent via {provider_used}. Prompt: {prompt[:100]}",
            )
        return ToolResult(
            success=False, output="",
            error="Image was generated but failed to send to Telegram.",
        )
