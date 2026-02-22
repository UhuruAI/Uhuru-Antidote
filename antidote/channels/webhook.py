"""HTTP webhook channel for Antidote.

Runs a FastAPI server alongside the Telegram bot so that external services
(Zapier, n8n, GitHub Actions, Shopify, etc.) can trigger the AI agent over HTTP.

Webhook URL:
    POST http://your-server:8080/webhook/{secret_token}

Request body (JSON):
    {
        "prompt":  "Summarize today's sales figures",
        "chat_id": "123456789"   // optional: Telegram chat_id for the reply
    }

Response (JSON):
    {
        "ok":       true,
        "response": "Here are today's sales figures: ..."
    }

If chat_id is provided AND a response sender is registered, the AI's reply is
also forwarded to that Telegram chat — so you can trigger via Zapier and have
the reply delivered to your phone.

Health check:
    GET http://your-server:8080/health → { "ok": true }

Config (~/.antidote/config.json):
    {
        "channels": {
            "webhook": {
                "enabled": true,
                "port": 8080,
                "host": "0.0.0.0"
            }
        }
    }

The webhook secret is stored under "WEBHOOK_SECRET" in Antidote's SecretStore.
If not set, a random token is generated each run and printed to the log.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Callable, Awaitable

from antidote.channels.base import BaseChannel, IncomingMessage, OutgoingMessage

logger = logging.getLogger(__name__)

WEBHOOK_SENDER_ID = "webhook"
WEBHOOK_SENDER_NAME = "Webhook"


class WebhookChannel(BaseChannel):
    """FastAPI-based HTTP webhook channel.

    Usage (in main.py):
        webhook = WebhookChannel(config)
        await webhook.start(on_message=agent.process_message,
                            send_response=telegram_send_fn)
        # ... run bot ...
        await webhook.stop()
    """

    def __init__(self, config) -> None:
        self._config = config
        self._server_task: asyncio.Task | None = None
        self._uvicorn_server = None

    def _get_secret(self) -> str:
        """Return the webhook secret from SecretStore or generate a session token."""
        secret = self._config.get_secret("WEBHOOK_SECRET")
        if secret:
            return secret
        token = secrets.token_urlsafe(32)
        logger.warning(
            "No WEBHOOK_SECRET configured — using a one-time session token. "
            "Set it permanently: add WEBHOOK_SECRET to your secrets store."
        )
        logger.warning("Session webhook token: %s", token)
        return token

    async def start(
        self,
        on_message: Callable[[IncomingMessage], Awaitable[str]],
        send_response: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> None:
        """Start the webhook server in a background asyncio task."""
        # Check config
        channels_cfg = self._config.channels
        webhook_cfg = channels_cfg.get("webhook", {})
        if hasattr(webhook_cfg, "to_dict"):
            webhook_cfg = webhook_cfg.to_dict()
        if not webhook_cfg or not webhook_cfg.get("enabled", False):
            logger.info(
                "Webhook channel is disabled. "
                "Set channels.webhook.enabled=true in config to enable."
            )
            return

        host = webhook_cfg.get("host", "0.0.0.0")
        port = int(webhook_cfg.get("port", 8080))
        secret = self._get_secret()

        try:
            import uvicorn
            from fastapi import FastAPI, HTTPException, Request
            from fastapi.responses import JSONResponse
        except ImportError:
            logger.warning(
                "fastapi/uvicorn not installed — webhook disabled. "
                "Install with: pip install fastapi uvicorn"
            )
            return

        app = FastAPI(title="Antidote Webhook", docs_url=None, redoc_url=None)

        @app.post("/webhook/{token}")
        async def handle_webhook(token: str, request: Request):
            if token != secret:
                raise HTTPException(status_code=403, detail="Invalid token")

            try:
                body = await request.json()
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid JSON body")

            prompt = (body.get("prompt") or "").strip()
            chat_id = str(body.get("chat_id") or "webhook").strip()

            if not prompt:
                raise HTTPException(status_code=400, detail="'prompt' field is required")

            incoming = IncomingMessage(
                text=prompt,
                sender_id=WEBHOOK_SENDER_ID,
                sender_name=WEBHOOK_SENDER_NAME,
                chat_id=chat_id,
                timestamp=time.time(),
            )

            try:
                response = await on_message(incoming)
            except Exception as exc:
                logger.error("Webhook agent error: %s", exc)
                raise HTTPException(status_code=500, detail="Agent processing failed")

            # Optionally forward response to Telegram
            if response and send_response and chat_id != "webhook":
                asyncio.create_task(send_response(chat_id, response))

            return JSONResponse({"ok": True, "response": response or ""})

        @app.get("/health")
        async def health():
            return {"ok": True, "service": "antidote"}

        uvicorn_config = uvicorn.Config(
            app=app,
            host=host,
            port=port,
            log_level="warning",
        )
        self._uvicorn_server = uvicorn.Server(uvicorn_config)
        self._server_task = asyncio.create_task(self._uvicorn_server.serve())
        logger.info("Webhook server started on http://%s:%d/webhook/<token>", host, port)
        logger.info("Webhook token (first 12 chars): %s...", secret[:12])

    async def send(self, message: OutgoingMessage) -> None:
        """Webhook responses are returned inline in the HTTP response body."""
        pass  # No-op: responses go back via the HTTP JSON response

    async def stop(self) -> None:
        """Gracefully shut down the webhook server."""
        if self._uvicorn_server is not None:
            self._uvicorn_server.should_exit = True
        if self._server_task is not None:
            try:
                await asyncio.wait_for(self._server_task, timeout=5.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                self._server_task.cancel()
            self._server_task = None
        logger.info("Webhook server stopped")
