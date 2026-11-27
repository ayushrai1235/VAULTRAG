from enum import Enum


class ErrorCode(str, Enum):
    """Structured error codes enforced across ingestion, authz, and generation."""

    ERR_ENCRYPTED_PDF = "ERR_ENCRYPTED_PDF"
    ERR_EMPTY_TEXT = "ERR_EMPTY_TEXT"
    ERR_CORRUPTED_FILE = "ERR_CORRUPTED_FILE"
    ERR_FILE_TOO_LARGE = "ERR_FILE_TOO_LARGE"
    ERR_PAGE_LIMIT_EXCEEDED = "ERR_PAGE_LIMIT_EXCEEDED"
    ERR_UNSUPPORTED_MIME = "ERR_UNSUPPORTED_MIME"
    AUTHZ_UNAVAILABLE = "AUTHZ_UNAVAILABLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"


class DemoPersona(str, Enum):
    """Fixed synthetic identities allowed strictly in APP_ENV=demo."""

    ACME_ADMIN = "acme_admin"
    ACME_HR = "acme_hr_user"
    ACME_RESTRICTED = "acme_restricted_user"
    GLOBEX_ADMIN = "globex_admin"
