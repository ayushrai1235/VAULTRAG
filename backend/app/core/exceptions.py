from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.core.constants import ErrorCode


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
    """Attach structured VaultRAG exception handlers to the FastAPI app."""

    @app.exception_handler(VaultRAGError)
    async def vaultrag_error_handler(_: Request, exc: VaultRAGError) -> JSONResponse:
        payload: dict[str, str] = {"detail": exc.detail}
        if exc.code:
            payload["code"] = exc.code
        headers = (
            {"WWW-Authenticate": "Bearer"}
            if exc.status_code == status.HTTP_401_UNAUTHORIZED
            else None
        )
        return JSONResponse(status_code=exc.status_code, content=payload, headers=headers)
