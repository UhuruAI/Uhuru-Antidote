"""URL, YouTube, and podcast summarizer tool for Antidote.

Three tools exposed to the LLM:
  summarize_url      — fetch a web page and summarize its main content
  summarize_youtube  — download audio from a YouTube URL, transcribe with
                       Whisper, then summarize
  summarize_podcast  — same pipeline as YouTube but accepts any direct
                       audio/podcast URL (MP3, M4A, OGG, etc.)

Dependencies (all optional — each tool degrades gracefully if missing):
  trafilatura  — web article extraction (pip install trafilatura)
  yt-dlp       — YouTube/podcast audio download (pip install yt-dlp)
  openai-whisper — transcription (pip install openai-whisper)

The LLM summarization step uses the configured Antidote provider, so
no extra API key is needed beyond what's already set up.
"""

from __future__ import annotations

import logging
import os
import tempfile

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

# Maximum characters of extracted text fed to the LLM
_MAX_TEXT_CHARS = 12_000
# Maximum characters in the final summary output
_MAX_SUMMARY_CHARS = 2_000


def _fetch_url_text(url: str) -> str | None:
    """Fetch a web page and extract its main readable text via trafilatura."""
    try:
        import trafilatura
    except ImportError:
        logger.warning(
            "trafilatura not installed — install with: pip install trafilatura"
        )
        return None

    try:
        downloaded = trafilatura.fetch_url(url)
        if not downloaded:
            return None
        text = trafilatura.extract(downloaded, include_comments=False, include_tables=False)
        return text
    except Exception as exc:
        logger.error("trafilatura failed for %s: %s", url, exc)
        return None


def _download_audio(url: str, output_dir: str) -> str | None:
    """Download audio from a URL using yt-dlp. Returns path to downloaded file."""
    try:
        import yt_dlp
    except ImportError:
        logger.warning(
            "yt-dlp not installed — install with: pip install yt-dlp"
        )
        return None

    output_template = os.path.join(output_dir, "audio.%(ext)s")
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_template,
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "64",
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        # Find the downloaded file
        for fname in os.listdir(output_dir):
            if fname.startswith("audio."):
                return os.path.join(output_dir, fname)
        return None
    except Exception as exc:
        logger.error("yt-dlp download failed for %s: %s", url, exc)
        return None


async def _summarize_text_with_llm(text: str, topic_hint: str = "") -> str:
    """Use the configured LLM provider to summarize a block of text."""
    from antidote.providers import get_provider
    from antidote.providers.base import Message

    truncated = text[:_MAX_TEXT_CHARS]
    if len(text) > _MAX_TEXT_CHARS:
        truncated += "\n\n[... content truncated for length ...]"

    hint = f" about '{topic_hint}'" if topic_hint else ""
    system = (
        "You are a concise summarizer. When given text from an article, video transcript, "
        "or podcast, produce a clear summary with:\n"
        "1. A one-sentence TL;DR\n"
        "2. 3-5 key takeaways as bullet points\n"
        "3. Any important names, numbers, or dates mentioned\n"
        f"Keep the total summary under {_MAX_SUMMARY_CHARS} characters."
    )
    messages = [
        Message(role="system", content=system),
        Message(
            role="user",
            content=f"Please summarize the following content{hint}:\n\n{truncated}",
        ),
    ]

    provider = get_provider()
    response = await provider.chat(messages)
    return response.content


class SummarizeURLTool(BaseTool):
    """Fetch a web page and return an LLM-generated summary."""

    name = "summarize_url"
    description = (
        "Fetch a web page and summarize its main content. "
        "Provide the full URL of the article, blog post, or news page. "
        "Returns a TL;DR and key takeaways."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The full URL of the web page to summarize.",
            },
            "topic": {
                "type": "string",
                "description": "Optional hint about what aspect to focus on in the summary.",
            },
        },
        "required": ["url"],
    }

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        topic = kwargs.get("topic", "").strip()

        if not url:
            return ToolResult(success=False, output="", error="url is required")
        if not (url.startswith("http://") or url.startswith("https://")):
            return ToolResult(success=False, output="", error="url must start with http:// or https://")

        text = _fetch_url_text(url)
        if not text:
            return ToolResult(
                success=False,
                output="",
                error=(
                    "Could not extract text from the URL. "
                    "The page may be paywalled, JavaScript-heavy, or require login. "
                    "Ensure trafilatura is installed (pip install trafilatura)."
                ),
            )

        try:
            summary = await _summarize_text_with_llm(text, topic_hint=topic or url)
            return ToolResult(
                success=True,
                output=f"Summary of {url}:\n\n{summary}",
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Summarization failed: {exc}")


class SummarizeYouTubeTool(BaseTool):
    """Download a YouTube video's audio, transcribe it, and summarize."""

    name = "summarize_youtube"
    description = (
        "Download the audio from a YouTube video, transcribe it with Whisper, "
        "and return a summary with key takeaways. "
        "Provide the full YouTube URL. Works on videos up to ~60 minutes."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The full YouTube URL (e.g. https://youtube.com/watch?v=...).",
            },
            "model": {
                "type": "string",
                "description": "Whisper model size: tiny, base, small, medium. Default: base.",
                "enum": ["tiny", "base", "small", "medium"],
                "default": "base",
            },
        },
        "required": ["url"],
    }

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        model_name = kwargs.get("model", "base")

        if not url:
            return ToolResult(success=False, output="", error="url is required")

        with tempfile.TemporaryDirectory(prefix="antidote_yt_") as tmpdir:
            audio_path = _download_audio(url, tmpdir)
            if not audio_path:
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        "Could not download audio from the YouTube URL. "
                        "Ensure yt-dlp is installed (pip install yt-dlp) and "
                        "ffmpeg is available on the system."
                    ),
                )

            try:
                from antidote.tools.whisper_tool import transcribe_audio
                transcript = transcribe_audio(audio_path, model_name=model_name)
            except Exception as exc:
                return ToolResult(
                    success=False, output="", error=f"Transcription failed: {exc}"
                )

            if not transcript:
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        "Whisper returned an empty transcript. "
                        "The video may be silent, music-only, or in an unsupported language. "
                        "Try a larger Whisper model (e.g. model='small')."
                    ),
                )

        try:
            summary = await _summarize_text_with_llm(transcript, topic_hint=url)
            return ToolResult(
                success=True,
                output=f"YouTube summary ({url}):\n\n{summary}",
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Summarization failed: {exc}")


class SummarizePodcastTool(BaseTool):
    """Download audio from a podcast/direct audio URL, transcribe, and summarize."""

    name = "summarize_podcast"
    description = (
        "Download audio from a podcast episode or direct audio URL (MP3, M4A, OGG), "
        "transcribe it with Whisper, and return a summary with key takeaways. "
        "Accepts direct audio file URLs or podcast episode links supported by yt-dlp."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "URL of the podcast episode or direct audio file.",
            },
            "model": {
                "type": "string",
                "description": "Whisper model size: tiny, base, small, medium. Default: base.",
                "enum": ["tiny", "base", "small", "medium"],
                "default": "base",
            },
        },
        "required": ["url"],
    }

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        model_name = kwargs.get("model", "base")

        if not url:
            return ToolResult(success=False, output="", error="url is required")

        with tempfile.TemporaryDirectory(prefix="antidote_podcast_") as tmpdir:
            # Try yt-dlp for everything (handles both streaming platforms and
            # direct audio URLs)
            audio_path = _download_audio(url, tmpdir)

            # Fallback: if yt-dlp fails on a raw audio URL, try a direct download
            if not audio_path and url.lower().endswith((".mp3", ".m4a", ".ogg", ".wav", ".flac")):
                try:
                    import urllib.request
                    ext = url.split(".")[-1].lower()
                    audio_path = os.path.join(tmpdir, f"audio.{ext}")
                    urllib.request.urlretrieve(url, audio_path)
                except Exception as exc:
                    logger.warning("Direct audio download failed: %s", exc)
                    audio_path = None

            if not audio_path:
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        "Could not download audio from the URL. "
                        "Ensure yt-dlp is installed (pip install yt-dlp) and "
                        "ffmpeg is available on the system."
                    ),
                )

            try:
                from antidote.tools.whisper_tool import transcribe_audio
                transcript = transcribe_audio(audio_path, model_name=model_name)
            except Exception as exc:
                return ToolResult(
                    success=False, output="", error=f"Transcription failed: {exc}"
                )

            if not transcript:
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        "Whisper returned an empty transcript. "
                        "The audio may be silent or in an unsupported language."
                    ),
                )

        try:
            summary = await _summarize_text_with_llm(transcript, topic_hint=url)
            return ToolResult(
                success=True,
                output=f"Podcast summary ({url}):\n\n{summary}",
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Summarization failed: {exc}")
