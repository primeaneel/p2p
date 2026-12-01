"""Unit tests for Tron BIP-44 HD Wallet address and private key derivation."""

from __future__ import annotations

import pytest
from p2p_domain.blockchain import (
    bip39_seed_from_mnemonic,
    derive_tron_address_from_mnemonic,
    derive_tron_key_from_seed,
    derive_tron_private_key_from_mnemonic,
    is_valid_trc20_address,
)

SAMPLE_MNEMONIC = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"


def test_bip39_seed_generation_is_deterministic() -> None:
    seed1 = bip39_seed_from_mnemonic(SAMPLE_MNEMONIC)
    seed2 = bip39_seed_from_mnemonic(SAMPLE_MNEMONIC)
    assert seed1 == seed2
    assert len(seed1) == 64


def test_bip39_seed_with_passphrase() -> None:
    seed_plain = bip39_seed_from_mnemonic(SAMPLE_MNEMONIC)
    seed_passphrase = bip39_seed_from_mnemonic(
        SAMPLE_MNEMONIC, passphrase="secure_passphrase"
    )
    assert seed_plain != seed_passphrase


def test_derive_tron_key_from_seed() -> None:
    seed = bip39_seed_from_mnemonic(SAMPLE_MNEMONIC)
    addr0, key0 = derive_tron_key_from_seed(seed, 0)
    addr1, key1 = derive_tron_key_from_seed(seed, 1)

    assert is_valid_trc20_address(addr0)
    assert is_valid_trc20_address(addr1)
    assert addr0 != addr1
    assert key0 != key1
    assert len(key0) == 64
    assert len(key1) == 64


def test_derive_tron_address_matches_key() -> None:
    addr0 = derive_tron_address_from_mnemonic(SAMPLE_MNEMONIC, 0)
    priv0 = derive_tron_private_key_from_mnemonic(SAMPLE_MNEMONIC, 0)
    seed = bip39_seed_from_mnemonic(SAMPLE_MNEMONIC)
    expected_addr, expected_priv = derive_tron_key_from_seed(seed, 0)

    assert addr0 == expected_addr
    assert priv0 == expected_priv


def test_derive_negative_index_raises() -> None:
    seed = bip39_seed_from_mnemonic(SAMPLE_MNEMONIC)
    with pytest.raises(ValueError, match="must be non-negative"):
        derive_tron_key_from_seed(seed, -1)
