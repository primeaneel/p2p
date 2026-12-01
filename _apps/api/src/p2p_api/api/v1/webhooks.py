"""Webhook endpoints for external payment providers (Crypto Pay / @send)."""

from __future__ import annotations

import contextlib
import json
import logging
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request, status
from p2p_domain.crypto_pay import verify_crypto_pay_signature
from p2p_domain.finance import quantize_usdt
from sqlalchemy import select

from p2p_api.api.deps import DbSessionDep, SettingsDep
from p2p_api.db.models import AccountType, LedgerEntry, OwnerType, User
from p2p_api.services.ledger import deposit_to_account

logger = logging.getLogger("p2p_api.api.v1.webhooks")

router = APIRouter(prefix="/v1/webhooks", tags=["webhooks"])


@router.post("/crypto-pay", status_code=status.HTTP_200_OK)
async def handle_crypto_pay_webhook(
    request: Request,
    session: DbSessionDep,
    settings: SettingsDep,
    signature: Annotated[str | None, Header(alias="crypto-pay-api-signature")] = None,
) -> dict[str, Any]:
    """Handle incoming Crypto Pay (@send / @CryptoBot) webhook updates."""
    raw_body = await request.body()
    token = settings.crypto_pay_api_token or ""

    # Signature verification
    if (
        not settings.crypto_pay_mock
        and token
        and not token.startswith("mock")
        and (
            not signature or not verify_crypto_pay_signature(token, raw_body, signature)
        )
    ):
        logger.warning("Crypto Pay webhook signature verification failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Crypto Pay webhook signature",
        )

    try:
        data = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed JSON body",
        ) from exc

    update_type = data.get("update_type")
    if update_type != "invoice_paid":
        logger.info("Ignoring non-invoice_paid Crypto Pay update: %s", update_type)
        return {"ok": True, "ignored": update_type}

    invoice_data = data.get("payload", {})
    invoice_id = invoice_data.get("invoice_id")
    if not invoice_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing invoice_id in payload",
        )

    # Resolve user
    user_id_str = invoice_data.get("payload")
    target_user: User | None = None
    if user_id_str:
        with contextlib.suppress(ValueError, TypeError):
            target_user = (
                await session.execute(select(User).where(User.id == UUID(user_id_str)))
            ).scalar_one_or_none()

    if target_user is None:
        logger.warning(
            "Crypto Pay webhook could not resolve user from payload: %s",
            user_id_str,
        )
        return {"ok": True, "error": "User not found for invoice"}

    amount_raw = invoice_data.get("amount") or invoice_data.get("paid_amount")
    if not amount_raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing amount in invoice payload",
        )

    amount_usdt = quantize_usdt(Decimal(str(amount_raw)))
    idempotency_key = f"crypto_pay:invoice:{invoice_id}"
    first_key = f"{idempotency_key}:0"

    # Idempotency check before posting
    existing_tx = (
        await session.execute(
            select(LedgerEntry.transaction_id).where(
                LedgerEntry.idempotency_key == first_key
            )
        )
    ).scalar_one_or_none()

    if existing_tx is not None:
        logger.info(
            "Crypto Pay invoice webhook already processed",
            extra={"invoice_id": invoice_id, "tx_id": str(existing_tx)},
        )
        return {
            "ok": True,
            "invoice_id": invoice_id,
            "user_id": str(target_user.id),
            "amount_usdt": str(amount_usdt),
            "processed": False,
        }

    # Double-entry ledger deposit
    tx_id = await deposit_to_account(
        session,
        owner_type=OwnerType.USER,
        owner_id=target_user.id,
        account_type=AccountType.USER_AVAILABLE,
        amount_usdt=amount_usdt,
        reference_id=uuid4(),
        idempotency_key=idempotency_key,
    )
    await session.commit()

    logger.info(
        "Successfully credited user via Crypto Pay invoice",
        extra={
            "user_id": str(target_user.id),
            "invoice_id": invoice_id,
            "amount_usdt": str(amount_usdt),
            "tx_id": str(tx_id) if tx_id else "already_processed",
        },
    )

    return {
        "ok": True,
        "invoice_id": invoice_id,
        "user_id": str(target_user.id),
        "amount_usdt": str(amount_usdt),
        "processed": tx_id is not None,
    }
