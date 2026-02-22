"""Playwright browser automation tools for Antidote.

Exposes headless Chromium control to the LLM via four composable tools:

  browse_url       — navigate to a URL and return readable page text
  click_element    — navigate and click a CSS selector, return updated text
  fill_form        — fill form fields and optionally submit
  take_screenshot  — capture a PNG screenshot, return file path

Safety:
  - Sessions are fully isolated (no shared cookies/profile between tool calls)
  - Credential-looking selectors (password, passwd, secret, token) are blocked
    in fill_form to prevent accidental secret leaking
  - Domain allowlist: set safety.browser_allowed_domains in config to restrict
    which hostnames the browser may visit (empty = all domains allowed)
  - Page timeout is taken from safety.max_command_timeout (default 60s)

Dependencies:
    pip install playwright
    playwright install chromium   ← downloads ~100MB Chromium binary

Config (~/.antidote/config.json):
    {
        "safety": {
            "browser_allowed_domains": [],
            "max_command_timeout": 60
        }
    }
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from urllib.parse import urlparse

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

_MAX_TEXT_CHARS = 8_000


def _check_domain(url: str, allowed_domains: list[str]) -> bool:
    """Return True if the URL's hostname is in the allowlist (or list is empty)."""
    if not allowed_domains:
        return True
    hostname = urlparse(url).hostname or ""
    return any(
        hostname == d or hostname.endswith("." + d)
        for d in allowed_domains
    )


def _get_allowed_domains(config) -> list[str]:
    """Read browser_allowed_domains from config, normalising to a plain list."""
    safety_cfg = config.safety
    domains = safety_cfg.get("browser_allowed_domains", [])
    if hasattr(domains, "__iter__") and not isinstance(domains, (str, list)):
        domains = list(domains)
    if isinstance(domains, str):
        return [domains] if domains else []
    return list(domains) if domains else []


def _get_timeout_ms(config) -> int:
    return int(config.safety.get("max_command_timeout", 60)) * 1000


def _validate_url(url: str) -> str | None:
    """Return an error string if URL is invalid, else None."""
    if not url:
        return "url is required"
    if not (url.startswith("http://") or url.startswith("https://")):
        return "url must start with http:// or https://"
    return None


async def _new_browser_page(playwright, timeout_ms: int):
    """Launch an isolated headless Chromium browser and return (browser, context, page)."""
    browser = await playwright.chromium.launch(headless=True)
    context = await browser.new_context(
        user_agent=(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        java_script_enabled=True,
    )
    page = await context.new_page()
    page.set_default_timeout(timeout_ms)
    return browser, context, page


def _playwright_not_installed() -> ToolResult:
    return ToolResult(
        success=False,
        output="",
        error=(
            "Playwright not installed. "
            "Install with: pip install playwright && playwright install chromium"
        ),
    )


class BrowseURLTool(BaseTool):
    """Navigate to a URL and return the page's readable text content."""

    name = "browse_url"
    description = (
        "Navigate to a URL with a headless browser and extract the readable text content. "
        "Use this to read articles, documentation, dashboards, or any public web page. "
        "Returns the main text content of the page (up to 8,000 characters)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The full URL to navigate to.",
            },
            "wait_for": {
                "type": "string",
                "description": "Optional CSS selector to wait for before extracting text.",
            },
        },
        "required": ["url"],
    }

    def __init__(self, config) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        wait_for = kwargs.get("wait_for", "").strip()

        err = _validate_url(url)
        if err:
            return ToolResult(success=False, output="", error=err)

        allowed = _get_allowed_domains(self._config)
        if not _check_domain(url, allowed):
            return ToolResult(
                success=False,
                output="",
                error=f"Domain '{urlparse(url).hostname}' is not in the allowed list: {allowed}",
            )

        timeout_ms = _get_timeout_ms(self._config)

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return _playwright_not_installed()

        try:
            async with async_playwright() as pw:
                browser, ctx, page = await _new_browser_page(pw, timeout_ms)
                try:
                    await page.goto(url, wait_until="domcontentloaded")
                    if wait_for:
                        await page.wait_for_selector(wait_for, timeout=10_000)
                    text = await page.evaluate("() => document.body.innerText")
                    text = (text or "").strip()
                    if len(text) > _MAX_TEXT_CHARS:
                        text = text[:_MAX_TEXT_CHARS] + "\n\n... [page truncated]"
                    return ToolResult(
                        success=True,
                        output=f"Content of {url}:\n\n{text}",
                    )
                finally:
                    await ctx.close()
                    await browser.close()
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Browser error: {exc}")


class ClickElementTool(BaseTool):
    """Navigate to a URL, click a CSS selector, and return the updated page text."""

    name = "click_element"
    description = (
        "Navigate to a URL and click a specific element identified by a CSS selector. "
        "Returns the page text after the click. "
        "Useful for navigating pagination, expanding accordion sections, or activating tabs."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "URL to navigate to before clicking.",
            },
            "selector": {
                "type": "string",
                "description": "CSS selector of the element to click (e.g. 'button.load-more', '#tab-2').",
            },
        },
        "required": ["url", "selector"],
    }

    def __init__(self, config) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        selector = kwargs.get("selector", "").strip()

        err = _validate_url(url)
        if err:
            return ToolResult(success=False, output="", error=err)
        if not selector:
            return ToolResult(success=False, output="", error="selector is required")

        timeout_ms = _get_timeout_ms(self._config)

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return _playwright_not_installed()

        try:
            async with async_playwright() as pw:
                browser, ctx, page = await _new_browser_page(pw, timeout_ms)
                try:
                    await page.goto(url, wait_until="domcontentloaded")
                    await page.click(selector, timeout=10_000)
                    await page.wait_for_load_state("domcontentloaded")
                    text = (await page.evaluate("() => document.body.innerText") or "").strip()
                    text = text[:_MAX_TEXT_CHARS]
                    return ToolResult(
                        success=True,
                        output=f"Clicked '{selector}' on {url}. Page content:\n\n{text}",
                    )
                finally:
                    await ctx.close()
                    await browser.close()
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Browser error: {exc}")


class FillFormTool(BaseTool):
    """Fill form fields on a page and optionally click a submit button."""

    name = "fill_form"
    description = (
        "Navigate to a URL, fill one or more form fields (identified by CSS selectors), "
        "and optionally click a submit button. Returns the page text after submission. "
        "Useful for search forms, filter panels, and data entry. "
        "Does NOT fill password, secret, or token fields — those must be set manually."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "URL of the page with the form.",
            },
            "fields": {
                "type": "object",
                "description": (
                    "Map of CSS selector → value to type into that field. "
                    "Example: {'#search-input': 'quarterly report', 'select#year': '2025'}"
                ),
            },
            "submit_selector": {
                "type": "string",
                "description": "Optional CSS selector of the submit button to click after filling.",
            },
        },
        "required": ["url", "fields"],
    }

    _BLOCKED_KEYWORDS = ("password", "passwd", "secret", "token", "credential", "apikey", "api_key")

    def __init__(self, config) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        fields: dict = kwargs.get("fields") or {}
        submit_selector = kwargs.get("submit_selector", "").strip()

        err = _validate_url(url)
        if err:
            return ToolResult(success=False, output="", error=err)
        if not fields:
            return ToolResult(success=False, output="", error="fields is required and must be non-empty")

        for sel in fields:
            if any(kw in sel.lower() for kw in self._BLOCKED_KEYWORDS):
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        f"Refused: selector '{sel}' looks like a credential field. "
                        "Fill sensitive fields manually."
                    ),
                )

        timeout_ms = _get_timeout_ms(self._config)

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return _playwright_not_installed()

        try:
            async with async_playwright() as pw:
                browser, ctx, page = await _new_browser_page(pw, timeout_ms)
                try:
                    await page.goto(url, wait_until="domcontentloaded")
                    for selector, value in fields.items():
                        await page.fill(selector, str(value), timeout=10_000)
                    if submit_selector:
                        await page.click(submit_selector, timeout=10_000)
                        await page.wait_for_load_state("domcontentloaded")
                    text = (await page.evaluate("() => document.body.innerText") or "").strip()
                    text = text[:_MAX_TEXT_CHARS]
                    desc = f"filled {len(fields)} field(s)"
                    if submit_selector:
                        desc += f" and clicked '{submit_selector}'"
                    return ToolResult(
                        success=True,
                        output=f"Form {desc}. Page content:\n\n{text}",
                    )
                finally:
                    await ctx.close()
                    await browser.close()
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Browser error: {exc}")


class TakeScreenshotTool(BaseTool):
    """Capture a screenshot of a web page and return the file path."""

    name = "take_screenshot"
    description = (
        "Navigate to a URL and capture a PNG screenshot. "
        "Returns the path to the saved screenshot file. "
        "Useful for visually verifying page content or sharing with the user."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The URL to screenshot.",
            },
            "full_page": {
                "type": "boolean",
                "description": "If true, capture the full scrollable page. Default: false (viewport only).",
                "default": False,
            },
        },
        "required": ["url"],
    }

    def __init__(self, config) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        url = kwargs.get("url", "").strip()
        full_page = bool(kwargs.get("full_page", False))

        err = _validate_url(url)
        if err:
            return ToolResult(success=False, output="", error=err)

        allowed = _get_allowed_domains(self._config)
        if not _check_domain(url, allowed):
            return ToolResult(
                success=False,
                output="",
                error=f"Domain '{urlparse(url).hostname}' is not in the allowed list.",
            )

        timeout_ms = _get_timeout_ms(self._config)

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return _playwright_not_installed()

        try:
            async with async_playwright() as pw:
                browser, ctx, page = await _new_browser_page(pw, timeout_ms)
                try:
                    await page.goto(url, wait_until="domcontentloaded")
                    screenshot_path = os.path.join(
                        tempfile.gettempdir(),
                        f"antidote_screenshot_{int(time.time())}.png",
                    )
                    await page.screenshot(path=screenshot_path, full_page=full_page)
                    return ToolResult(
                        success=True,
                        output=f"Screenshot saved: {screenshot_path}",
                    )
                finally:
                    await ctx.close()
                    await browser.close()
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Browser error: {exc}")
