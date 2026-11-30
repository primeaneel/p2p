"""Tests for automated TRC-20 blockchain deposit listener and ledger crediting."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
import pytest
from conftest import TestEnv, assert_ledger_zero_sum
from p2p_api.db.models import User
from p2p_api.services.deposit_listener import (
    TronDepositListener,
)
from p2p_api.services.ledger import get_or_create_account
from p2p_domain.blockchain import (
    parse_trc20_transfer_event,
)
from p2p_domain.enums import AccountType, OwnerType


def make_sample_trongrid_contract_event(
    *,
    tx_hash: str,
    from_hex: str,
    to_hex: str,
    raw_value: str,
    timestamp: int,
) -> dict[str, Any]:
    """Construct synthetic TronGrid contract Transfer event dictionary."""
    return {
        "transaction_id": tx_hash,
        "block_timestamp": timestamp,
        "caller_contract_address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
        "result": {
            "0": from_hex,
            "1": to_hex,
            "2": raw_value,
            "from": from_hex,
            "to": to_hex,
            "value": raw_value,
        },
    }


def make_sample_trongrid_account_tx(
    *,
    tx_hash: str,
    from_base58: str,
    to_base58: str,
    raw_value: str,
    timestamp: int,
) -> dict[str, Any]:
    """Construct synthetic TronGrid account TRC-20 transaction dictionary."""
    return {
        "transaction_id": tx_hash,
        "block_timestamp": timestamp,
        "from": from_base58,
        "to": to_base58,
        "type": "Transfer",
        "value": raw_value,
        "token_info": {
            "symbol": "USDT",
            "address": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
            "decimals": 6,
        },
    }


def test_parse_trc20_transfer_event_variants() -> None:
    contract_event = make_sample_trongrid_contract_event(
        tx_hash="abc123txhash",
        from_hex="41a614f803b6fd780986a42c78ec9c7f77e6ded13c",
        to_hex="41512759e661be3d5483246ebc194a861ec3f13fef",
        raw_value="100000000",
        timestamp=1700000000000,
    )
    parsed = parse_trc20_transfer_event(contract_event)
    assert parsed is not None
    assert parsed.tx_hash == "abc123txhash"
    assert parsed.amount_usdt == Decimal("100.000000")
    assert parsed.to_address.startswith("T")
    assert parsed.block_timestamp == 1700000000000

    account_tx = make_sample_trongrid_account_tx(
        tx_hash="def456txhash",
        from_base58="TXxxx11111111111111111111111111111",
        to_base58="TYyyy22222222222222222222222222222",
        raw_value="50000000",
        timestamp=1700000005000,
    )
    parsed_acc = parse_trc20_transfer_event(account_tx)
    assert parsed_acc is not None
    assert parsed_acc.amount_usdt == Decimal("50.000000")
    assert parsed_acc.to_address == "TYyyy22222222222222222222222222222"

    invalid_event = {"transaction_id": "bad", "result": {"value": "-5"}}
    assert parse_trc20_transfer_event(invalid_event) is None


@pytest.mark.anyio
async def test_tron_deposit_listener_poll_and_crediting(test_env: TestEnv) -> None:
    alice_addr = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
    bob_addr = "TWS1bT1e67X9jU1N9bFw29mH1oP3zV4xKq"
    unknown_addr = "TJm6u6xP7e1oP3zV4xKqN9bFw29mH1oP3z"

    alice = User(
        id=uuid4(),
        telegram_id=888111,
        role="user",
        deposit_trc20_address=alice_addr,
        is_banned=False,
    )
    bob = User(
        id=uuid4(),
        telegram_id=888222,
        role="user",
        deposit_trc20_address=bob_addr,
        is_banned=False,
    )
    test_env.sync_session.add_all([alice, bob])
    test_env.sync_session.commit()

    events_payload = {
        "data": [
            make_sample_trongrid_contract_event(
                tx_hash="0xalice_tx_1",
                from_hex="41512759e661be3d5483246ebc194a861ec3f13fef",
                to_hex=alice_addr,
                raw_value="150000000",
                timestamp=1700000010000,
            ),
            make_sample_trongrid_contract_event(
                tx_hash="0xbob_tx_1",
                from_hex="41512759e661be3d5483246ebc194a861ec3f13fef",
                to_hex=bob_addr,
                raw_value="75000000",
                timestamp=1700000020000,
            ),
            make_sample_trongrid_contract_event(
                tx_hash="0xother_tx_1",
                from_hex="41512759e661be3d5483246ebc194a861ec3f13fef",
                to_hex=unknown_addr,
                raw_value="999000000",
                timestamp=1700000030000,
            ),
        ],
        "success": True,
    }

    def custom_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=events_payload)

    mock_http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(custom_transport_handler)
    )

    listener = TronDepositListener(test_env.settings, test_env.fake_redis)
    results = await listener.poll_and_process(
        test_env.async_session,
        http_client=mock_http_client,
    )

    assert len(results) == 2
    credited_hashes = {r.tx_hash for r in results if r.is_credited}
    assert "0xalice_tx_1" in credited_hashes
    assert "0xbob_tx_1" in credited_hashes

    alice_account = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=alice.id,
    )
    assert alice_account.balance_usdt == Decimal("150.000000")

    bob_account = await get_or_create_account(
        test_env.async_session,
        account_type=AccountType.USER_AVAILABLE,
        owner_type=OwnerType.USER,
        owner_id=bob.id,
    )
    assert bob_account.balance_usdt == Decimal("75.000000")

    assert_ledger_zero_sum(test_env.sync_session)

    replay_results = await listener.poll_and_process(
        test_env.async_session,
        http_client=mock_http_client,
        custom_min_timestamp=1700000000000,
    )
    assert len(replay_results) == 2
    assert all(r.is_credited is False for r in replay_results)

    test_env.sync_session.refresh(alice_account)
    assert alice_account.balance_usdt == Decimal("150.000000")
    assert_ledger_zero_sum(test_env.sync_session)


def test_poll_trc20_deposits_celery_task_disabled(test_env: TestEnv) -> None:
    from p2p_api.tasks.blockchain import poll_trc20_deposits_task

    test_env.settings.tron_listener_enabled = False
    result = poll_trc20_deposits_task()
    assert result == []
