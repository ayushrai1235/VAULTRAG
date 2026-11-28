import logging
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.constants import ErrorCode

logger = logging.getLogger("vaultrag.errors")


class VaultRAGError(Exception):
    """Base application error carrying an HTTP status code and optional structured code."""

    def __init__(
        self,
        detail: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        code: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.code = code


class AuthenticationError(VaultRAGError):
    """Raised when credentials or JWT verification fail."""

    def __init__(self, detail: str = "Invalid or expired credentials") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_401_UNAUTHORIZED)


class ForbiddenError(VaultRAGError):
    """Raised when an authenticated caller lacks a required capability."""

    def __init__(self, detail: str = "Forbidden") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_403_FORBIDDEN)


class ResourceNotFoundError(VaultRAGError):
    """Uniform 404 anti-enumeration error for missing or unauthorized direct resources."""

    def __init__(self, detail: str = "Resource not found") -> None:
        super().__init__(detail=detail, status_code=status.HTTP_404_NOT_FOUND)


class AuthzUnavailableError(VaultRAGError):
    """Fail-closed 503 error raised when PostgreSQL authz/membership resolution fails."""

    def __init__(
        self,
        detail: str = "Unable to verify access permissions right now. Please try again.",
    ) -> None:
        super().__init__(
            detail=detail,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=ErrorCode.AUTHZ_UNAVAILABLE.value,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach structured, non-leaking VaultRAG exception handlers to the FastAPI app."""

    @app.exception_handler(VaultRAGError)
    async def vaultrag_error_handler(_: Request, exc: VaultRAGError) -> JSONResponse:
        payload: dict[str, Any] = {"detail": exc.detail}
        if exc.code:
            payload["code"] = exc.code
        if exc.status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR:
            payload["trace_id"] = str(uuid4())
        headers = (
            {"WWW-Authenticate": "Bearer"}
            if exc.status_code == status.HTTP_401_UNAUTHORIZED
            else None
        )
        return JSONResponse(status_code=exc.status_code, content=payload, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _: Request, exc: RequestValidationError
    ) -> JSONResponse:
        trace_id = str(uuid4())
        sanitized_errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid input")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": "Request validation failed.",
                "code": "VALIDATION_ERROR",
                "trace_id": trace_id,
                "errors": sanitized_errors,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        trace_id = str(uuid4())
        logger.exception("Unhandled error trace_id=%s path=%s", trace_id, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "An internal error occurred.",
                "code": "INTERNAL_ERROR",
                "trace_id": trace_id,
            },
        )
