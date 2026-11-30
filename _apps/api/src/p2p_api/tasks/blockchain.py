"""Celery task for automated polling and processing of TRC-20 USDT deposits."""

from __future__ import annotations

import logging
from typing import Any

from p2p_api.core.config import get_settings
from p2p_api.core.metrics import record_tron_listener_failure
from p2p_api.db.redis import get_redis_client
from p2p_api.db.session import get_session_factory
from p2p_api.services.alerting import OpsAlertService
from p2p_api.services.deposit_listener import TronDepositListener
from p2p_api.tasks.celery_app import celery_app, run_async

logger = logging.getLogger(__name__)


async def execute_poll_trc20_deposits() -> list[dict[str, Any]]:
    """Execute asynchronous detection and crediting of incoming TRC-20 deposits."""
    settings = get_settings()
    redis_client = get_redis_client(settings)
    listener = TronDepositListener(settings, redis_client)
    session_factory = get_session_factory()

    async with session_factory() as session:
        results = await listener.poll_and_process(session)

    return [
        {
            "tx_hash": r.tx_hash,
            "user_id": str(r.user_id),
            "amount_usdt": str(r.amount_usdt),
            "to_address": r.to_address,
            "is_credited": r.is_credited,
        }
        for r in results
    ]


@celery_app.task(name="p2p_api.tasks.blockchain.poll_trc20_deposits_task")
def poll_trc20_deposits_task() -> list[dict[str, Any]]:
    """Celery task invoking periodic TRC-20 blockchain deposit polling."""
    settings = get_settings()
    if not settings.tron_listener_enabled:
        return []
    try:
        return run_async(execute_poll_trc20_deposits())
    except Exception as exc:
        record_tron_listener_failure()
        logger.exception("Failed during periodic TRC-20 deposit polling: %s", exc)
        try:
            alert_service = OpsAlertService(settings)
            run_async(
                alert_service.send_ops_alert(
                    title="Tron Deposit Polling Failure",
                    message=f"TRC-20 deposit listener failed: {exc}",
                    severity="warning",
                    context={"error": str(exc)},
                )
            )
        except Exception:
            pass
        return []
