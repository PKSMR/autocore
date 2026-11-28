from __future__ import annotations

import logging
from typing import Any
from zoneinfo import ZoneInfoNotFoundError

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError

logger = logging.getLogger(__name__)


class AutoCoreError(Exception):
    """Base structured domain exception for AutoCore."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: dict[str, Any] | None = None,
        recoverable: bool = True,
        recovery_hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        self.recoverable = recoverable
        self.recovery_hint = recovery_hint


class StalePlanVersionError(AutoCoreError):
    def __init__(self, expected_version: int, actual_version: int) -> None:
        super().__init__(
            code="STALE_PLAN_VERSION",
            message=(
                f"The plan has been updated (your version {expected_version}, "
                f"current version {actual_version}). Please review the latest plan before approving."
            ),
            status_code=status.HTTP_409_CONFLICT,
            details={"expected_version": expected_version, "current_version": actual_version},
            recoverable=True,
            recovery_hint="Reload the current plan and review the updated actions.",
        )


class NotFoundError(AutoCoreError):
    def __init__(self, resource: str, resource_id: str) -> None:
        super().__init__(
            code="NOT_FOUND",
            message=f"{resource} '{resource_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"resource": resource, "resource_id": resource_id},
            recoverable=False,
        )


class ValidationDomainError(AutoCoreError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="VALIDATION_ERROR",
            message=message,
            status_code=422,
            details=details,
            recoverable=True,
        )


class PolicyRejectionError(AutoCoreError):
    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            code="POLICY_REJECTED",
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            details=details,
            recoverable=False,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Register safe structured error handlers without leaking internal stack traces."""

    @app.exception_handler(AutoCoreError)
    async def handle_autocore_error(_request: Request, exc: AutoCoreError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "recoverable": exc.recoverable,
                    "recovery_hint": exc.recovery_hint,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        safe_errors = [
            {
                "loc": [str(part) for part in err.get("loc", [])],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": {
                    "code": "REQUEST_VALIDATION_ERROR",
                    "message": "The request contained invalid or missing fields.",
                    "details": {"fields": safe_errors},
                    "recoverable": True,
                    "recovery_hint": "Check the highlighted fields and try again.",
                }
            },
        )

    @app.exception_handler(PydanticValidationError)
    async def handle_pydantic_validation_error(_request: Request, exc: PydanticValidationError) -> JSONResponse:
        safe_errors = [
            {
                "loc": [str(part) for part in err.get("loc", [])],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": safe_errors[0]["msg"] if safe_errors else "Invalid parameters provided.",
                    "details": {"fields": safe_errors},
                    "recoverable": True,
                    "recovery_hint": "Check the highlighted fields and try again.",
                }
            },
        )

    @app.exception_handler(ZoneInfoNotFoundError)
    async def handle_zoneinfo_error(_request: Request, exc: ZoneInfoNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": f"Unknown timezone: {exc}",
                    "details": {},
                    "recoverable": True,
                    "recovery_hint": "Provide a valid IANA timezone such as Asia/Kolkata or UTC.",
                }
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Log full traceback server-side while never exposing raw exception text to API callers.
        logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected internal error occurred. No unapproved actions were executed.",
                    "details": {},
                    "recoverable": True,
                    "recovery_hint": "Please retry or check application logs.",
                }
            },
        )
