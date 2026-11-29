"""Blockchain primitives and USDT TRC-20 address/fee validation helpers using tronpy."""

from __future__ import annotations

from decimal import Decimal

from tronpy.keys import is_address

USDT_TRC20_CONTRACT_MAINNET = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
DEFAULT_TRC20_ENERGY_REQUIRED = 32_000
DEFAULT_SUN_PER_ENERGY = 420
SUN_PER_TRX = Decimal("1000000")


def is_valid_trc20_address(address: str) -> bool:
    """Validate whether the given string is a valid Base58Check Tron (TRC-20) address."""
    if not address or not address.startswith("T") or len(address) != 34:
        return False
    try:
        return bool(is_address(address.strip()))
    except Exception:
        return False


def is_usdt_trc20_contract(contract_address: str) -> bool:
    """Check if address matches official Tether USDT TRC-20 contract."""
    return contract_address.strip() == USDT_TRC20_CONTRACT_MAINNET


def estimate_trc20_transfer_fee_sun(
    energy_required: int = DEFAULT_TRC20_ENERGY_REQUIRED,
    sun_per_energy: int = DEFAULT_SUN_PER_ENERGY,
) -> int:
    """Calculate burned SUN fee for a TRC-20 token transfer when no energy is staked."""
    return energy_required * sun_per_energy


def sun_to_trx(sun_amount: int) -> Decimal:
    """Convert amount in SUN (10^-6 TRX) to TRX Decimal."""
    return Decimal(sun_amount) / SUN_PER_TRX
