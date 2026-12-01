"""BIP-44 HD Wallet address allocation and key derivation service for TRC-20 deposits."""

from __future__ import annotations

from p2p_domain.blockchain import (
    bip39_seed_from_mnemonic,
    derive_tron_address_from_mnemonic,
    derive_tron_key_from_seed,
)
from p2p_domain.exceptions import InvalidPayloadError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tronpy.keys import PrivateKey

from p2p_api.core.config import Settings
from p2p_api.db.models import User


async def allocate_user_deposit_address(
    session: AsyncSession,
    *,
    user: User,
    settings: Settings,
) -> str:
    """Assign or return the user's deterministic BIP-44 TRC-20 deposit address."""
    if user.deposit_trc20_address:
        return user.deposit_trc20_address

    mnemonic = (settings.tron_hd_wallet_mnemonic or "").strip()
    if not mnemonic:
        if settings.environment == "production":
            raise InvalidPayloadError(
                "HD Wallet mnemonic is not configured for production deposit address generation"
            )
        address = PrivateKey.random().public_key.to_base58check_address()
        user.deposit_trc20_address = address
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return address

    max_index_stmt = select(func.max(User.deposit_account_index))
    current_max = (await session.execute(max_index_stmt)).scalar_one_or_none()
    next_index = 0 if current_max is None else int(current_max) + 1

    address = derive_tron_address_from_mnemonic(
        mnemonic,
        next_index,
        passphrase=settings.tron_hd_wallet_passphrase,
    )
    user.deposit_account_index = next_index
    user.deposit_trc20_address = address
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return address


def derive_user_deposit_private_key(
    user: User,
    *,
    settings: Settings,
) -> str:
    """Derive the private key hex for a user's deposit address and verify address match."""
    mnemonic = (settings.tron_hd_wallet_mnemonic or "").strip()
    if not mnemonic:
        raise InvalidPayloadError("HD Wallet mnemonic is not configured")
    if user.deposit_account_index is None:
        raise InvalidPayloadError(
            f"User {user.id} has no deposit_account_index for HD key derivation"
        )

    seed = bip39_seed_from_mnemonic(
        mnemonic, passphrase=settings.tron_hd_wallet_passphrase
    )
    derived_address, private_key_hex = derive_tron_key_from_seed(
        seed, user.deposit_account_index
    )
    if user.deposit_trc20_address and derived_address != user.deposit_trc20_address:
        raise InvalidPayloadError(
            f"Derived address {derived_address} does not match stored deposit address "
            f"{user.deposit_trc20_address} for user {user.id}"
        )
    return private_key_hex
