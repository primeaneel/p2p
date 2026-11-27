"""Canonical API error classes matching docs/API_CONTRACTS.md."""

from __future__ import annotations

from fastapi import status


class ApiError(Exception):
    """Structured domain/API error rendered in the standard error envelope."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class InvalidPayloadError(ApiError):
    def __init__(self, message: str = "Invalid request payload") -> None:
        super().__init__(status.HTTP_400_BAD_REQUEST, "INVALID_PAYLOAD", message)


class UnauthorizedError(ApiError):
    def __init__(self, message: str = "Invalid API key or signature") -> None:
        super().__init__(status.HTTP_401_UNAUTHORIZED, "UNAUTHORIZED", message)


class OrderNotFoundError(ApiError):
    def __init__(self, message: str = "Order not found") -> None:
        super().__init__(status.HTTP_404_NOT_FOUND, "ORDER_NOT_FOUND", message)


class QrDuplicateError(ApiError):
    def __init__(self, message: str = "QR code has already been submitted") -> None:
        super().__init__(status.HTTP_409_CONFLICT, "QR_DUPLICATE", message)


class IdempotencyConflictError(ApiError):
    def __init__(
        self,
        message: str = "merchant_order_id already exists with different parameters",
    ) -> None:
        super().__init__(status.HTTP_409_CONFLICT, "IDEMPOTENCY_CONFLICT", message)


class InvalidOrderStateError(ApiError):
    def __init__(
        self, message: str = "Operation not allowed in current order state"
    ) -> None:
        super().__init__(status.HTTP_409_CONFLICT, "INVALID_ORDER_STATE", message)


class QrInvalidFormatError(ApiError):
    def __init__(self, message: str = "QR code format is not supported") -> None:
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "QR_INVALID_FORMAT", message
        )


class QrAmountMismatchError(ApiError):
    def __init__(self, message: str = "QR amount does not match amount_rub") -> None:
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "QR_AMOUNT_MISMATCH", message
        )


class QrTtlTooLowError(ApiError):
    def __init__(
        self, message: str = "Remaining dynamic QR TTL is below 120 seconds"
    ) -> None:
        super().__init__(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "QR_TTL_TOO_LOW", message
        )


class MaintenanceModeError(ApiError):
    def __init__(self, message: str = "Platform is in maintenance mode") -> None:
        super().__init__(
            status.HTTP_503_SERVICE_UNAVAILABLE, "MAINTENANCE_MODE", message
        )


class InsufficientBalanceError(ApiError):
    def __init__(self, message: str = "Insufficient available balance") -> None:
        super().__init__(status.HTTP_409_CONFLICT, "INSUFFICIENT_BALANCE", message)
