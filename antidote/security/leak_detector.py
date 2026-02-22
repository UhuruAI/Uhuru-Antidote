"""Secret and PII leak detection for tool inputs and outputs.

Scans tool arguments and results for API keys, passwords, and PII before
they are passed to the LLM or written to logs. Detected secrets are
redacted in-place and an alert is logged.

Patterns detected:
  - API keys: OpenAI (sk-), Anthropic, GitHub (ghp_/gho_/ghs_), AWS, etc.
  - Bearer tokens and Authorization headers
  - High-entropy strings (likely random keys/passwords)
  - Email addresses, phone numbers, SSNs (PII)
"""

from __future__ import annotations

import logging
import math
import re
import string

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Regex patterns for known secret formats
# ---------------------------------------------------------------------------

_SECRET_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("OpenAI/Anthropic key",  re.compile(r"sk-[A-Za-z0-9_\-]{20,}")),
    ("Anthropic key",         re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
    ("GitHub PAT",            re.compile(r"gh[posa]_[A-Za-z0-9]{36,}")),
    ("AWS key ID",            re.compile(r"AKIA[0-9A-Z]{16}")),
    ("AWS secret",            re.compile(r"[A-Za-z0-9/+]{40}")),
    ("Bearer token",          re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*")),
    ("Authorization header",  re.compile(r"[Aa]uthorization[:\s]+[A-Za-z0-9\-._~+/]+=*")),
    ("Generic API key",       re.compile(r"(?i)api[_\-]?key[=:\s]+[A-Za-z0-9\-._~+/]{16,}")),
    ("Generic password",      re.compile(r"(?i)password[=:\s]+\S{8,}")),
    ("Generic secret",        re.compile(r"(?i)secret[=:\s]+\S{8,}")),
    ("Generic token",         re.compile(r"(?i)token[=:\s]+[A-Za-z0-9\-._~+/]{16,}")),
]

_PII_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("Email address",  re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Z|a-z]{2,}\b")),
    ("Phone number",   re.compile(r"\b(\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")),
    ("US SSN",         re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("Credit card",    re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
]

# Minimum length for entropy check (short strings have naturally high entropy)
_MIN_ENTROPY_LEN = 20
_HIGH_ENTROPY_THRESHOLD = 4.2  # bits per character


def _shannon_entropy(text: str) -> float:
    """Calculate Shannon entropy of a string (bits per character)."""
    if not text:
        return 0.0
    freq: dict[str, int] = {}
    for ch in text:
        freq[ch] = freq.get(ch, 0) + 1
    length = len(text)
    return -sum((count / length) * math.log2(count / length) for count in freq.values())


def _is_high_entropy(token: str) -> bool:
    """Return True if the token looks like a random secret based on entropy."""
    if len(token) < _MIN_ENTROPY_LEN:
        return False
    # Must contain a mix of char classes to qualify (avoids flagging normal words)
    classes = sum([
        any(c in string.ascii_lowercase for c in token),
        any(c in string.ascii_uppercase for c in token),
        any(c in string.digits for c in token),
    ])
    if classes < 2:
        return False
    return _shannon_entropy(token) >= _HIGH_ENTROPY_THRESHOLD


def _redact(text: str, label: str) -> str:
    """Replace a detected secret value with a [REDACTED] placeholder."""
    return f"[REDACTED:{label}]"


def scan_and_redact(text: str, context: str = "output") -> tuple[str, list[str]]:
    """Scan text for secrets and PII. Redact matches in-place.

    Args:
        text: The string to scan (tool argument or result).
        context: Label for log messages ("input" or "output").

    Returns:
        (redacted_text, list_of_detections)
        detections is empty if nothing was found.
    """
    if not text:
        return text, []

    detections: list[str] = []
    result = text

    # Check known secret patterns
    for label, pattern in _SECRET_PATTERNS:
        for match in pattern.finditer(result):
            matched = match.group(0)
            detections.append(f"{label} in tool {context}")
            logger.warning(
                "SECURITY: Potential secret detected in tool %s — %s (redacted)",
                context,
                label,
            )
            result = result.replace(matched, _redact(matched, label))

    # Check PII patterns
    for label, pattern in _PII_PATTERNS:
        for match in pattern.finditer(result):
            matched = match.group(0)
            detections.append(f"{label} in tool {context}")
            logger.warning(
                "SECURITY: PII detected in tool %s — %s (redacted)",
                context,
                label,
            )
            result = result.replace(matched, _redact(matched, label))

    # Check for high-entropy tokens (word-level)
    for token in re.split(r'[\s\n\r,;"\'{}()\[\]]+', result):
        if _is_high_entropy(token):
            detections.append(f"High-entropy string in tool {context}")
            logger.warning(
                "SECURITY: High-entropy string detected in tool %s (redacted)",
                context,
            )
            result = result.replace(token, "[REDACTED:high-entropy]")

    return result, detections
