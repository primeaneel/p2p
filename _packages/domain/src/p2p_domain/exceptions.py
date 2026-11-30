"""Canonical domain/API error classes."""

from __future__ import annotations


class ApiError(Exception):
    """Structured domain/API error rendered in the standard error envelope."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class InvalidPayloadError(ApiError):
    def __init__(self, message: str = "Invalid request payload") -> None:
        super().__init__(400, "INVALID_PAYLOAD", message)


class UnauthorizedError(ApiError):
    def __init__(self, message: str = "Invalid API key or signature") -> None:
        super().__init__(401, "UNAUTHORIZED", message)


class OrderNotFoundError(ApiError):
    def __init__(self, message: str = "Order not found") -> None:
        super().__init__(404, "ORDER_NOT_FOUND", message)


class QrDuplicateError(ApiError):
    def __init__(self, message: str = "QR code has already been submitted") -> None:
        super().__init__(409, "QR_DUPLICATE", message)


class IdempotencyConflictError(ApiError):
    def __init__(
        self,
        message: str = "merchant_order_id already exists with different parameters",
    ) -> None:
        super().__init__(409, "IDEMPOTENCY_CONFLICT", message)


class InvalidOrderStateError(ApiError):
    def __init__(
        self, message: str = "Operation not allowed in current order state"
    ) -> None:
        super().__init__(409, "INVALID_ORDER_STATE", message)


class QrInvalidFormatError(ApiError):
    def __init__(self, message: str = "QR code format is not supported") -> None:
        super().__init__(422, "QR_INVALID_FORMAT", message)


class QrAmountMismatchError(ApiError):
    def __init__(self, message: str = "QR amount does not match amount_rub") -> None:
        super().__init__(422, "QR_AMOUNT_MISMATCH", message)


class QrTtlTooLowError(ApiError):
    def __init__(
        self, message: str = "Remaining dynamic QR TTL is below 120 seconds"
    ) -> None:
        super().__init__(422, "QR_TTL_TOO_LOW", message)


class MaintenanceModeError(ApiError):
    def __init__(self, message: str = "Platform is in maintenance mode") -> None:
        super().__init__(503, "MAINTENANCE_MODE", message)


class InsufficientBalanceError(ApiError):
    def __init__(self, message: str = "Insufficient available balance") -> None:
        super().__init__(409, "INSUFFICIENT_BALANCE", message)


class ForbiddenError(ApiError):
    def __init__(self, message: str = "Operation forbidden") -> None:
        super().__init__(403, "FORBIDDEN", message)


class ResourceNotFoundError(ApiError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(404, "NOT_FOUND", message)


NotFoundError = ResourceNotFoundError


class ConflictError(ApiError):
    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(409, "CONFLICT", message)


class InsufficientFundsError(ApiError):
    def __init__(self, message: str = "Insufficient available USDT balance") -> None:
        super().__init__(422, "INSUFFICIENT_FUNDS", message)


InvalidStateTransitionError = InvalidOrderStateError


class TwoFactorRequiredError(ApiError):
    def __init__(self, message: str = "Invalid or missing 2FA TOTP code") -> None:
        super().__init__(403, "TWO_FACTOR_INVALID", message)


class WhitelistLockedError(ApiError):
    def __init__(
        self,
        message: str = "Withdrawal address is not whitelisted or still in 24h security lock",
    ) -> None:
        super().__init__(403, "WHITELIST_LOCKED", message)


class WithdrawalPolicyError(ApiError):
    def __init__(
        self,
        message: str = "Withdrawal violates minimum amount, fee, or frequency policy",
    ) -> None:
        super().__init__(422, "WITHDRAWAL_POLICY_VIOLATION", message)


class TooManyCancellationsError(ApiError):
    def __init__(
        self, message: str = "Hourly order cancellation limit exceeded"
    ) -> None:
        super().__init__(429, "TOO_MANY_CANCELLATIONS", message)


class BankLimitExceededError(ApiError):
    def __init__(
        self, message: str = "No active bank profile with sufficient daily limit"
    ) -> None:
        super().__init__(409, "BANK_LIMIT_EXCEEDED", message)


class TraderOfflineError(ApiError):
    def __init__(
        self, message: str = "Trader must be online and unbanned to accept orders"
    ) -> None:
        super().__init__(409, "TRADER_OFFLINE", message)


class OrderAmountOutOfTierLimitsError(ApiError):
    def __init__(
        self, message: str = "Order amount is outside Starter tier RUB limits"
    ) -> None:
        super().__init__(422, "ORDER_AMOUNT_OUT_OF_LIMITS", message)


class RateLimitExceededError(ApiError):
    def __init__(
        self, message: str = "Rate limit exceeded. Please try again later."
    ) -> None:
        super().__init__(429, "RATE_LIMIT_EXCEEDED", message)


class FeeStationError(ApiError):
    def __init__(self, message: str = "Tron Fee Station energy rental failed") -> None:
        super().__init__(502, "FEE_STATION_ERROR", message)
