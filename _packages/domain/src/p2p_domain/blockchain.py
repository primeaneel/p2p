"""Blockchain primitives and USDT TRC-20 address/fee validation helpers using tronpy."""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from tronpy.hdwallet.deterministic import HDPath
from tronpy.keys import PrivateKey, is_address, to_base58check_address

USDT_TRC20_CONTRACT_MAINNET = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
USDT_TRC20_DECIMALS = 6
USDT_TRC20_UNIT = Decimal("1000000")
DEFAULT_TRC20_ENERGY_REQUIRED = 32_000
DEFAULT_TRC20_ENERGY_NEW_ACCOUNT = 65_000
DEFAULT_SUN_PER_ENERGY = 420
DEFAULT_RENTAL_SUN_PER_ENERGY = 80
SUN_PER_TRX = Decimal("1000000")
TRON_BIP44_COIN_TYPE = 195
DEFAULT_TRON_BIP44_PATH_PREFIX = f"m/44'/{TRON_BIP44_COIN_TYPE}'/0'/0"


def bip39_seed_from_mnemonic(mnemonic: str, passphrase: str = "") -> bytes:
    """Generate 512-bit binary seed from BIP-39 mnemonic words and optional passphrase."""
    mnemonic_normalized = unicodedata.normalize("NFKD", mnemonic.strip())
    salt_normalized = unicodedata.normalize("NFKD", f"mnemonic{passphrase}")
    return hashlib.pbkdf2_hmac(
        "sha512",
        mnemonic_normalized.encode("utf-8"),
        salt_normalized.encode("utf-8"),
        2048,
    )


def derive_tron_key_from_seed(
    seed: bytes,
    index: int,
    *,
    account: int = 0,
    change: int = 0,
) -> tuple[str, str]:
    """Derive Tron Base58Check address and private key hex from binary seed via BIP-44 path."""
    if index < 0:
        raise ValueError("Address derivation index must be non-negative")
    path = f"m/44'/{TRON_BIP44_COIN_TYPE}'/{account}'/{change}/{index}"
    priv_bytes = HDPath(path).derive(seed)
    priv = PrivateKey(priv_bytes)
    return priv.public_key.to_base58check_address(), priv.hex()


def derive_tron_address_from_mnemonic(
    mnemonic: str,
    index: int,
    *,
    passphrase: str = "",
    account: int = 0,
    change: int = 0,
) -> str:
    """Derive Tron Base58Check public address for a user index from master mnemonic."""
    seed = bip39_seed_from_mnemonic(mnemonic, passphrase=passphrase)
    address, _ = derive_tron_key_from_seed(seed, index, account=account, change=change)
    return address


def derive_tron_private_key_from_mnemonic(
    mnemonic: str,
    index: int,
    *,
    passphrase: str = "",
    account: int = 0,
    change: int = 0,
) -> str:
    """Derive private key hex for a user deposit address index to execute sweeping."""
    seed = bip39_seed_from_mnemonic(mnemonic, passphrase=passphrase)
    _, private_key = derive_tron_key_from_seed(
        seed, index, account=account, change=change
    )
    return private_key


@dataclass(frozen=True, slots=True)
class ParsedTrc20Transfer:
    """Normalized representation of a confirmed TRC-20 token transfer on the Tron network."""

    tx_hash: str
    from_address: str
    to_address: str
    amount_usdt: Decimal
    block_timestamp: int


@dataclass(frozen=True, slots=True)
class EnergySavingsCalculation:
    """Calculated economic savings from renting Tron Energy via Fee Station vs direct TRX burn."""

    energy_units: int
    burn_trx: Decimal
    rent_trx: Decimal
    savings_trx: Decimal
    savings_percent: Decimal


@dataclass(frozen=True, slots=True)
class EnergyRentalOrder:
    """Representation of an on-demand Tron Energy delegation order via Fee Station."""

    rental_id: str
    provider: str
    recipient_address: str
    energy_amount: int
    duration_hours: int
    cost_trx: Decimal
    status: str
    tx_hash: str | None = None


def calculate_energy_savings(
    energy_units: int = DEFAULT_TRC20_ENERGY_REQUIRED,
    *,
    sun_per_energy_burn: int = DEFAULT_SUN_PER_ENERGY,
    sun_per_energy_rent: int = DEFAULT_RENTAL_SUN_PER_ENERGY,
) -> EnergySavingsCalculation:
    """Calculate exact TRX cost comparison and percentage savings between burning TRX vs renting energy."""
    burn_sun = energy_units * sun_per_energy_burn
    rent_sun = energy_units * sun_per_energy_rent
    burn_trx = Decimal(burn_sun) / SUN_PER_TRX
    rent_trx = Decimal(rent_sun) / SUN_PER_TRX
    savings_trx = burn_trx - rent_trx
    savings_pct = (
        (savings_trx / burn_trx * Decimal(100)).quantize(Decimal("0.01"))
        if burn_trx > 0
        else Decimal("0.00")
    )
    return EnergySavingsCalculation(
        energy_units=energy_units,
        burn_trx=burn_trx,
        rent_trx=rent_trx,
        savings_trx=savings_trx,
        savings_percent=savings_pct,
    )


def normalize_tron_address(raw_address: str) -> str:
    """Convert hex address format to Base58Check Tron address, or return stripped Base58 string."""
    cleaned = raw_address.strip()
    if cleaned.startswith("T"):
        return cleaned
    if cleaned.startswith("41"):
        try:
            return to_base58check_address(cleaned)
        except Exception:
            return cleaned
    return cleaned


def is_valid_trc20_address(address: str) -> bool:
    """Validate whether the given string is a valid Base58Check Tron (TRC-20) address."""
    if not address or not address.startswith("T") or len(address) != 34:
        return False
    try:
        return bool(is_address(address.strip()))
    except Exception:
        return False


def is_usdt_trc20_contract(
    contract_address: str,
    expected_contract: str | None = None,
) -> bool:
    """Check if address matches official Tether USDT TRC-20 contract (mainnet default or configured custom/testnet)."""
    target = (expected_contract or USDT_TRC20_CONTRACT_MAINNET).strip()
    return contract_address.strip() == target


def estimate_trc20_transfer_fee_sun(
    energy_required: int = DEFAULT_TRC20_ENERGY_REQUIRED,
    sun_per_energy: int = DEFAULT_SUN_PER_ENERGY,
) -> int:
    """Calculate burned SUN fee for a TRC-20 token transfer when no energy is staked."""
    return energy_required * sun_per_energy


def sun_to_trx(sun_amount: int) -> Decimal:
    """Convert amount in SUN (10^-6 TRX) to TRX Decimal."""
    return Decimal(sun_amount) / SUN_PER_TRX


def _extract_trc20_raw_value(event_data: dict[str, Any]) -> str | None:
    """Extract raw value string from either contract event or account transaction payload."""
    if "result" in event_data and isinstance(event_data["result"], dict):
        result_dict = event_data["result"]
        return str(result_dict.get("value") or result_dict.get("1") or "")
    if "value" in event_data:
        return str(event_data["value"])
    return None


def _extract_trc20_parties(event_data: dict[str, Any]) -> tuple[str, str]:
    """Extract from and to address strings from event payload."""
    if "result" in event_data and isinstance(event_data["result"], dict):
        result_dict = event_data["result"]
        raw_from = str(result_dict.get("from") or result_dict.get("0") or "")
        raw_to = str(result_dict.get("to") or result_dict.get("1") or "")
        return normalize_tron_address(raw_from), normalize_tron_address(raw_to)
    raw_from = str(event_data.get("from") or "")
    raw_to = str(event_data.get("to") or "")
    return normalize_tron_address(raw_from), normalize_tron_address(raw_to)


def parse_trc20_transfer_event(
    event_data: dict[str, Any],
) -> ParsedTrc20Transfer | None:
    """Parse a TronGrid TRC-20 Transfer event or transaction into a verified ParsedTrc20Transfer."""
    tx_hash = (
        event_data.get("transaction_id")
        or event_data.get("transactionHash")
        or event_data.get("tx_hash")
    )
    if not tx_hash or not isinstance(tx_hash, str):
        return None

    raw_val_str = _extract_trc20_raw_value(event_data)
    if not raw_val_str:
        return None

    try:
        raw_amount_int = int(raw_val_str)
        if raw_amount_int <= 0:
            return None
        amount_usdt = Decimal(raw_amount_int) / USDT_TRC20_UNIT
    except ValueError, ArithmeticError:
        return None

    from_addr, to_addr = _extract_trc20_parties(event_data)
    if not from_addr or not to_addr:
        return None

    raw_timestamp = (
        event_data.get("block_timestamp")
        or event_data.get("blockTimestamp")
        or event_data.get("timestamp")
        or 0
    )
    block_timestamp = int(raw_timestamp)

    return ParsedTrc20Transfer(
        tx_hash=tx_hash.strip(),
        from_address=from_addr,
        to_address=to_addr,
        amount_usdt=amount_usdt,
        block_timestamp=block_timestamp,
    )
