"""S3-compatible object storage service wrapper for backward compatibility."""

from p2p_storage import S3Config, S3ConfigProtocol, S3ReceiptStorage

__all__ = ["S3Config", "S3ConfigProtocol", "S3ReceiptStorage"]
