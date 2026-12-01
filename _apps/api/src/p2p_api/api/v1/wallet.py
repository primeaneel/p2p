"""Wallet API endpoints: balances, TRC-20 deposit, 2FA setup, whitelist, and withdrawals."""

from __future__ import annotations

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Query, status
from p2p_domain.blockchain import is_valid_trc20_address
from p2p_domain.exceptions import (
    InsufficientBalanceError,
    InvalidPayloadError,
    MaintenanceModeError,
    TwoFactorRequiredError,
    WithdrawalPolicyError,
)
from p2p_domain.finance import ZERO_USDT
from p2p_domain.security import verify_totp
from tronpy.keys import PrivateKey

from p2p_api.api.deps import AuthUserDep, DbSessionDep, RedisDep, SettingsDep
from p2p_api.api.schemas import (
    CryptoPayCreateInvoiceRequest,
    CryptoPayCreateInvoiceResponse,
    CryptoPayPayoutRequest,
    CryptoPayPayoutResponse,
    CryptoPayStatusResponse,
    DepositAddressResponse,
    Enable2FARequest,
    Enable2FAResponse,
    Setup2FAResponse,
    WalletBalanceResponse,
    WalletDepositSimulateRequest,
    WalletWhitelistRequest,
    WalletWhitelistResponse,
    WalletWithdrawRequest,
    WalletWithdrawResponse,
    WithdrawalResponse,
)
from p2p_api.db.models import AccountType, OwnerType, Withdrawal, WithdrawalStatus
from p2p_api.db.redis import is_circuit_breaker_active
from p2p_api.services.crypto_pay import CryptoPayClient
from p2p_api.services.finance_ops import (
    configure_whitelist_address,
    list_owner_withdrawals,
    request_withdrawal,
    setup_owner_totp,
)
from p2p_api.services.ledger import (
    complete_withdrawal_escrow,
    deposit_to_account,
    get_or_create_account,
    release_withdrawal_escrow,
    reserve_withdrawal_escrow,
)

router = APIRouter(prefix="/v1/wallet", tags=["wallet"])


def _to_withdrawal_response(w) -> WithdrawalResponse:
    return WithdrawalResponse(
        withdrawal_id=w.id,
        owner_type=w.owner_type,
        owner_id=w.owner_id,
        target_address=w.target_address,
        amount_usdt=f"{w.amount_usdt:.6f}",
        network_fee_usdt=f"{w.network_fee_usdt:.6f}",
        status=w.status,
        tx_hash=w.tx_hash,
        failure_reason=w.failure_reason,
        created_at=w.created_at,
        completed_at=w.completed_at,
    )


@router.get("/balance", response_model=WalletBalanceResponse)
@router.get("/balances", response_model=WalletBalanceResponse)
async def get_wallet_balances(
    user: AuthUserDep,
    session: DbSessionDep,
) -> WalletBalanceResponse:
    """Return available and frozen USDT balances, deposit address, and 2FA/whitelist status."""
    user_avail = await get_or_create_account(
        session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user.id,
    )
    user_frozen = await get_or_create_account(
        session,
        account_type=AccountType.USER_FROZEN,
        owner_type=OwnerType.USER,
        owner_id=user.id,
    )
    return WalletBalanceResponse(
        available_usdt=f"{user_avail.balance_usdt:.6f}",
        frozen_usdt=f"{user_frozen.balance_usdt:.6f}",
        deposit_trc20_address=user.deposit_trc20_address,
        is_2fa_enabled=user.is_2fa_enabled,
        withdrawal_whitelist_address=user.withdrawal_whitelist_address,
        whitelist_unlock_at=user.whitelist_unlock_at,
    )


@router.post("/deposit/address", response_model=DepositAddressResponse)
async def get_or_create_deposit_address(
    user: AuthUserDep,
    session: DbSessionDep,
) -> DepositAddressResponse:
    """Generate or retrieve dedicated TRC-20 USDT deposit address for the authenticated user."""
    if not user.deposit_trc20_address:
        address = PrivateKey.random().public_key.to_base58check_address()
        user.deposit_trc20_address = address
        session.add(user)
        await session.commit()
        await session.refresh(user)

    return DepositAddressResponse(
        address=user.deposit_trc20_address or "",
        currency="USDT",
        network="TRC20",
    )


@router.post("/deposit/simulate", response_model=WalletBalanceResponse)
async def simulate_wallet_deposit(
    body: WalletDepositSimulateRequest,
    user: AuthUserDep,
    session: DbSessionDep,
) -> WalletBalanceResponse:
    """Simulate on-chain TRC-20 deposit for dev/testing with Double-Entry Ledger."""
    await deposit_to_account(
        session,
        owner_type=OwnerType.USER,
        owner_id=user.id,
        account_type=AccountType.USER_AVAILABLE,
        amount_usdt=body.amount_usdt,
        reference_id=user.id,
        idempotency_key=f"deposit:sim:{user.id}:{uuid4()}",
    )
    await session.commit()
    return await get_wallet_balances(user=user, session=session)


@router.post("/2fa/setup", response_model=Setup2FAResponse)
async def setup_wallet_2fa(
    user: AuthUserDep,
    session: DbSessionDep,
) -> Setup2FAResponse:
    """Generate TOTP secret and standard otpauth provisioning URI for wallet 2FA."""
    secret, uri = await setup_owner_totp(
        session,
        owner_type=OwnerType.USER,
        owner_id=user.id,
    )
    return Setup2FAResponse(secret=secret, provisioning_uri=uri)


@router.post("/2fa/enable", response_model=Enable2FAResponse)
async def enable_wallet_2fa(
    body: Enable2FARequest,
    user: AuthUserDep,
    session: DbSessionDep,
) -> Enable2FAResponse:
    """Confirm TOTP code and activate 2FA protection for withdrawals and whitelist operations."""
    if not user.totp_secret:
        raise InvalidPayloadError(
            "2FA secret has not been set up yet. Call /2fa/setup first."
        )

    if not verify_totp(user.totp_secret, body.totp_code.strip()):
        raise TwoFactorRequiredError("Invalid 2FA TOTP code")

    user.is_2fa_enabled = True
    session.add(user)
    await session.commit()
    await session.refresh(user)

    return Enable2FAResponse(
        is_2fa_enabled=True,
        message="2FA successfully enabled",
    )


@router.post("/whitelist", response_model=WalletWhitelistResponse)
async def update_wallet_whitelist(
    body: WalletWhitelistRequest,
    user: AuthUserDep,
    session: DbSessionDep,
    settings: SettingsDep,
    x_2fa_code: Annotated[str | None, Header(alias="X-2FA-Code")] = None,
) -> WalletWhitelistResponse:
    """Set or update withdrawal whitelist TRC-20 address with mandatory 2FA and 24h lock delay."""
    totp = (x_2fa_code or body.totp_code or "").strip()
    if not totp:
        raise TwoFactorRequiredError(
            "Missing required 2FA code in X-2FA-Code header or payload"
        )

    if not user.totp_secret:
        raise TwoFactorRequiredError(
            "2FA must be enabled to configure whitelist address"
        )

    if not is_valid_trc20_address(body.address.strip()):
        raise WithdrawalPolicyError("Invalid TRC-20 address format")

    unlock_at = await configure_whitelist_address(
        session,
        settings=settings,
        owner_type=OwnerType.USER,
        owner_id=user.id,
        address=body.address.strip(),
        totp_code=totp,
    )
    return WalletWhitelistResponse(
        withdrawal_whitelist_address=body.address.strip(),
        whitelist_unlock_at=unlock_at,
    )


@router.post(
    "/withdraw",
    response_model=WalletWithdrawResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_wallet_withdrawal(
    body: WalletWithdrawRequest,
    user: AuthUserDep,
    session: DbSessionDep,
    redis_client: RedisDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_2fa_code: Annotated[str | None, Header(alias="X-2FA-Code")] = None,
) -> WalletWithdrawResponse:
    """Request a USDT withdrawal with 2FA, whitelist validation, and double-entry balance hold."""
    if not idempotency_key or not idempotency_key.strip():
        raise InvalidPayloadError("Missing required Idempotency-Key header")

    totp = (x_2fa_code or body.totp_code or "").strip()
    if not totp:
        raise TwoFactorRequiredError(
            "Missing required 2FA code in X-2FA-Code header or payload"
        )

    withdrawal = await request_withdrawal(
        session,
        settings=settings,
        owner_type=OwnerType.USER,
        owner_id=user.id,
        target_address=body.target_address.strip(),
        amount_usdt=body.amount_usdt,
        totp_code=totp,
        redis_client=redis_client,
    )
    return WalletWithdrawResponse(
        withdrawal_id=withdrawal.id,
        status=withdrawal.status,
        target_address=withdrawal.target_address,
        amount_usdt=f"{withdrawal.amount_usdt:.6f}",
        network_fee_usdt=f"{withdrawal.network_fee_usdt:.6f}",
        created_at=withdrawal.created_at,
    )


@router.get("/withdrawals", response_model=list[WithdrawalResponse])
async def get_wallet_withdrawals(
    user: AuthUserDep,
    session: DbSessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[WithdrawalResponse]:
    """List recent USDT withdrawal requests for the authenticated user."""
    withdrawals = await list_owner_withdrawals(
        session,
        owner_type=OwnerType.USER,
        owner_id=user.id,
        limit=limit,
    )
    return [_to_withdrawal_response(w) for w in withdrawals]


@router.post(
    "/crypto-pay/invoice",
    response_model=CryptoPayCreateInvoiceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_crypto_pay_invoice(
    body: CryptoPayCreateInvoiceRequest,
    user: AuthUserDep,
    settings: SettingsDep,
) -> CryptoPayCreateInvoiceResponse:
    """Create instant deposit invoice via Telegram @send (Crypto Bot)."""
    client = CryptoPayClient(settings)
    invoice = await client.create_invoice(
        amount=body.amount_usdt,
        asset=settings.crypto_pay_asset,
        description=body.description or f"Deposit for user {user.id}",
        payload=str(user.id),
    )
    return CryptoPayCreateInvoiceResponse(
        invoice_id=invoice.invoice_id,
        pay_url=invoice.pay_url,
        bot_invoice_url=invoice.bot_invoice_url,
        amount_usdt=f"{invoice.amount:.6f}",
        asset=invoice.asset,
        status=invoice.status,
        created_at=invoice.created_at,
    )


@router.post(
    "/crypto-pay/payout",
    response_model=CryptoPayPayoutResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_crypto_pay_payout(
    body: CryptoPayPayoutRequest,
    user: AuthUserDep,
    session: DbSessionDep,
    redis_client: RedisDep,
    settings: SettingsDep,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    x_2fa_code: Annotated[str | None, Header(alias="X-2FA-Code")] = None,
) -> CryptoPayPayoutResponse:
    """Request an instant zero-fee payout to Telegram ID via @send (Crypto Bot)."""
    if not idempotency_key or not idempotency_key.strip():
        raise InvalidPayloadError("Missing required Idempotency-Key header")

    if await is_circuit_breaker_active(redis_client):
        raise MaintenanceModeError(
            "Platform withdrawals temporarily paused by financial circuit breaker"
        )

    # 2FA check if enabled on user profile
    if user.is_2fa_enabled:
        totp = (x_2fa_code or body.totp_code or "").strip()
        if not totp or not verify_totp(user.totp_secret, totp):
            raise TwoFactorRequiredError("Invalid or missing 2FA TOTP code")

    target_tg_id = body.telegram_id or user.telegram_id
    if not target_tg_id:
        raise InvalidPayloadError(
            "Target telegram_id is required either in request body or linked to user profile"
        )

    # Check available balance
    user_avail = await get_or_create_account(
        session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=user.id,
    )
    if user_avail.balance_usdt < body.amount_usdt:
        raise InsufficientBalanceError(
            f"Insufficient available balance: {user_avail.balance_usdt} < {body.amount_usdt} USDT"
        )

    withdrawal_id = uuid4()
    withdrawal = Withdrawal(
        id=withdrawal_id,
        owner_type=OwnerType.USER.value,
        owner_id=user.id,
        target_address=f"tg:{target_tg_id}",
        amount_usdt=body.amount_usdt,
        network_fee_usdt=ZERO_USDT,
        status=WithdrawalStatus.PENDING.value,
    )
    session.add(withdrawal)
    await session.flush()

    # Reserve funds in escrow
    await reserve_withdrawal_escrow(
        session,
        owner_type=OwnerType.USER,
        owner_id=user.id,
        withdrawal_id=withdrawal_id,
        amount_usdt=body.amount_usdt,
        idempotency_key=f"escrow:reserve:{idempotency_key}",
    )
    await session.commit()

    # Execute transfer via CryptoPayClient
    client = CryptoPayClient(settings)
    try:
        transfer = await client.transfer(
            user_id=target_tg_id,
            amount=body.amount_usdt,
            asset=settings.crypto_pay_asset,
            spend_id=f"payout:{withdrawal_id}",
            comment=f"Payout withdrawal {withdrawal_id}",
        )
    except Exception as exc:
        # Release escrow back to user on failure
        await release_withdrawal_escrow(
            session,
            owner_type=OwnerType.USER,
            owner_id=user.id,
            withdrawal_id=withdrawal_id,
            amount_usdt=body.amount_usdt,
            idempotency_key=f"escrow:release:{idempotency_key}",
        )
        withdrawal.status = WithdrawalStatus.FAILED.value
        withdrawal.failure_reason = str(exc)
        session.add(withdrawal)
        await session.commit()
        raise

    # Complete escrow on success
    await complete_withdrawal_escrow(
        session,
        owner_type=OwnerType.USER,
        owner_id=user.id,
        withdrawal_id=withdrawal_id,
        amount_usdt=body.amount_usdt,
        network_fee_usdt=ZERO_USDT,
        idempotency_key=f"escrow:complete:{idempotency_key}",
    )
    withdrawal.status = WithdrawalStatus.COMPLETED.value
    withdrawal.tx_hash = f"cp_transfer_{transfer.transfer_id}"
    session.add(withdrawal)
    await session.commit()

    return CryptoPayPayoutResponse(
        transfer_id=transfer.transfer_id,
        user_id=transfer.user_id,
        amount_usdt=f"{transfer.amount:.6f}",
        asset=transfer.asset,
        status=transfer.status,
        completed_at=transfer.completed_at,
    )


@router.get(
    "/crypto-pay/status",
    response_model=CryptoPayStatusResponse,
)
async def get_crypto_pay_status(
    _user: AuthUserDep,
    settings: SettingsDep,
) -> CryptoPayStatusResponse:
    """Retrieve status and balance of Crypto Pay (@send) integration."""
    client = CryptoPayClient(settings)
    me = await client.get_me()
    balances_raw = await client.get_balance()
    balances = [
        {
            "asset": str(b.get("currency_code", "USDT")),
            "available": str(b.get("available", "0")),
        }
        for b in balances_raw
    ]
    return CryptoPayStatusResponse(
        enabled=settings.crypto_pay_enabled,
        bot_username=me.get("bot_username", "CryptoBot"),
        app_name=me.get("name", "P2P Processing"),
        balances=balances,
    )
