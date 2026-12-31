"""Every error leaves the API in one shape: {"error": {code, message, item_ids}}."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = logging.getLogger("packvision")
HTTP_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, item_ids: list[str] | None = None):
        self.status, self.code, self.message, self.item_ids = status, code, message, item_ids or []


def body(status: int, code: str, message: str, item_ids: list[str] | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message, "item_ids": item_ids or []}}, status)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, e: ApiError):
        return body(e.status, e.code, e.message, e.item_ids)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError):
        text = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
        return body(422, "INVALID_INPUT", text)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, e: HTTPException):
        return body(e.status_code, HTTP_CODES.get(e.status_code, "HTTP_ERROR"), str(e.detail))

    @app.exception_handler(Exception)
    async def unexpected(request: Request, e: Exception):
        log.error("Unhandled error on %s", request.url.path, exc_info=e)
        return body(500, "INTERNAL_ERROR", "Something went wrong. See the server log.")
