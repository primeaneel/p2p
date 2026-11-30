"""Ops Alerting Service for dispatching high-priority operational alerts to Telegram Ops."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from p2p_api.core.config import Settings

logger = logging.getLogger(__name__)


class OpsAlertService:
    """Dispatches operational alerts to Telegram Ops with fail-safe error isolation."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._http_client = http_client

    def _get_http_client(self) -> httpx.AsyncClient:
        return self._http_client or httpx.AsyncClient(timeout=10.0)

    async def send_ops_alert(
        self,
        *,
        title: str,
        message: str,
        severity: str = "critical",
        context: dict[str, Any] | None = None,
    ) -> bool:
        """Send an operational alert to Telegram Ops."""
        return await self._send_telegram_ops(title, message, severity, context)

    async def _send_telegram_ops(
        self,
        title: str,
        message: str,
        severity: str,
        context: dict[str, Any] | None,
    ) -> bool:
        chat_id = self.settings.telegram_ops_chat_id
        if not chat_id:
            return False

        icon = "🚨" if severity == "critical" else "⚠️"
        text = f"{icon} *[{severity.upper()}] {title}*\n\n{message}"
        if context:
            ctx_lines = "\n".join(f"• `{k}`: {v}" for k, v in context.items())
            text += f"\n\n*Context:*\n{ctx_lines}"

        client = self._get_http_client()
        try:
            if self.settings.telegram_bot_token:
                url = f"https://api.telegram.org/bot{self.settings.telegram_bot_token}/sendMessage"
            else:
                url = f"{self.settings.telegram_api_url.rstrip('/')}/sendMessage"

            payload = {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": "Markdown",
            }

            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                logger.info(
                    "Ops alert dispatched to Telegram chat %s: %s",
                    chat_id,
                    title,
                )
                return True
            logger.warning(
                "Telegram Ops alert failed with status %d: %s",
                resp.status_code,
                resp.text,
            )
        except Exception as exc:
            logger.warning("Failed to dispatch Telegram Ops alert: %s", exc)
        return False
