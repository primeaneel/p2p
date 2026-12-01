"""Tests for Crypto Pay API signature verification and domain models."""

from decimal import Decimal

from p2p_domain.crypto_pay import (
    CryptoPayInvoice,
    CryptoPayTransfer,
    compute_crypto_pay_signature,
    verify_crypto_pay_signature,
)


def test_crypto_pay_signature_verification_success():
    api_token = "12345:ABCdefGHIjklMNOpqrSTUvwxYZ"
    raw_body = b'{"update_id":1,"update_type":"invoice_paid"}'

    signature = compute_crypto_pay_signature(api_token, raw_body)
    assert len(signature) == 64
    assert verify_crypto_pay_signature(api_token, raw_body, signature) is True
    # Test case insensitivity and whitespace stripping
    assert (
        verify_crypto_pay_signature(api_token, raw_body, f"  {signature.upper()}  ")
        is True
    )


def test_crypto_pay_signature_verification_tampered():
    api_token = "12345:ABCdefGHIjklMNOpqrSTUvwxYZ"
    raw_body = b'{"update_id":1,"update_type":"invoice_paid"}'
    signature = compute_crypto_pay_signature(api_token, raw_body)

    tampered_body = b'{"update_id":1,"update_type":"invoice_paid","extra":1}'
    assert verify_crypto_pay_signature(api_token, tampered_body, signature) is False

    wrong_token = "99999:WrongToken"
    assert verify_crypto_pay_signature(wrong_token, raw_body, signature) is False
    assert verify_crypto_pay_signature("", raw_body, signature) is False
    assert verify_crypto_pay_signature(api_token, raw_body, "") is False


def test_crypto_pay_invoice_from_api_dict():
    data = {
        "invoice_id": 98765,
        "status": "paid",
        "hash": "abcdef123456",
        "asset": "USDT",
        "amount": "125.500000",
        "fee_asset": "USDT",
        "fee_amount": "0.100000",
        "pay_url": "https://t.me/CryptoBot?start=IV1234",
        "bot_invoice_url": "https://t.me/send?start=IV1234",
        "description": "Deposit for User 42",
        "payload": "user_id_uuid",
        "created_at": "2026-03-01T12:00:00Z",
        "paid_at": "2026-03-01T12:05:00Z",
    }
    invoice = CryptoPayInvoice.from_api_dict(data)
    assert invoice.invoice_id == 98765
    assert invoice.status == "paid"
    assert invoice.amount == Decimal("125.500000")
    assert invoice.fee_amount == Decimal("0.100000")
    assert invoice.bot_invoice_url == "https://t.me/send?start=IV1234"
    assert invoice.created_at is not None
    assert invoice.paid_at is not None


def test_crypto_pay_transfer_from_api_dict():
    data = {
        "transfer_id": 54321,
        "user_id": 123456789,
        "asset": "USDT",
        "amount": "50.000000",
        "status": "completed",
        "completed_at": "2026-03-01T12:10:00Z",
        "comment": "Withdrawal payout",
    }
    transfer = CryptoPayTransfer.from_api_dict(data)
    assert transfer.transfer_id == 54321
    assert transfer.user_id == 123456789
    assert transfer.amount == Decimal("50.000000")
    assert transfer.status == "completed"
    assert transfer.comment == "Withdrawal payout"
