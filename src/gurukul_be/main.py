import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from gurukul_be.api.responses import success_response
from gurukul_be.api.v1.auth import router as auth_router
from gurukul_be.api.v1.classroom import router as classroom_router
from gurukul_be.api.v1.conversations import router as learning_router
from gurukul_be.api.v1.dashboard import router as dashboard_router
from gurukul_be.api.v1.planner import router as planner_router
from gurukul_be.api.v1.practice import router as practice_router
from gurukul_be.core.config import get_settings
from gurukul_be.integrations.ai_client import AIServiceError
from gurukul_be.schemas.common import ApiResponse, HealthData, RootData

logger = logging.getLogger(__name__)

# Create the FastAPI application. Route decorators below attach endpoints to it.
app = FastAPI()


def _status_message(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Unknown Status Code"


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exception: RequestValidationError
) -> JSONResponse:
    errors = []
    for error in exception.errors():
        if error["type"] == "json_invalid":
            offset = next(
                (part for part in error["loc"] if isinstance(part, int)),
                None,
            )
            errors.append(
                {
                    "field": "body",
                    "message": (
                        f"Malformed JSON at character {offset}"
                        if offset is not None
                        else "Malformed JSON"
                    ),
                    "code": error["type"],
                }
            )
            continue
        errors.append(
            {
                "field": ".".join(
                    str(part) for part in error["loc"] if part != "body"
                ),
                "message": error["msg"],
                "code": error["type"],
            }
        )
    return JSONResponse(
        status_code=422,
        content={
            "status_code": 422,
            "message": _status_message(422),
            "detail": "Request validation failed",
            "errors": errors,
        },
    )


@app.exception_handler(AIServiceError)
async def ai_service_error_handler(
    request: Request, exception: AIServiceError
) -> JSONResponse:
    message = str(exception)
    logger.error(
        "AI service request failed "
        "(method=%s, path=%s, status_code=%s, code=%s, retryable=%s, request_id=%s): %s",
        request.scope.get("method", "unknown"),
        request.scope.get("path", "unknown"),
        exception.status_code,
        exception.code,
        exception.retryable,
        exception.request_id or "unknown",
        message,
    )
    return JSONResponse(
        status_code=exception.status_code,
        content={
            "status_code": exception.status_code,
            "message": _status_message(exception.status_code),
            "detail": message,
            "errors": [
                {
                    "code": exception.code,
                    "message": message,
                    "retryable": exception.retryable,
                    "request_id": exception.request_id,
                }
            ],
        },
    )


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(
    request: Request, exception: StarletteHTTPException
) -> JSONResponse:
    return JSONResponse(
        status_code=exception.status_code,
        headers=exception.headers,
        content={
            "status_code": exception.status_code,
            "message": _status_message(exception.status_code),
            "detail": exception.detail,
            "errors": [],
        },
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(
    request: Request, exception: Exception
) -> JSONResponse:
    logger.exception(
        "Unhandled request error (method=%s, path=%s)",
        request.scope.get("method", "unknown"),
        request.scope.get("path", "unknown"),
        exc_info=exception,
    )
    return JSONResponse(
        status_code=500,
        content={
            "status_code": 500,
            "message": _status_message(500),
            "detail": "An unexpected error occurred",
            "errors": [],
        },
    )


# Allow the local frontend to call this API from the browser.
# Change this URL if your frontend runs on a different host or port.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in get_settings().FRONTEND_ORIGINS.split(",")
        if origin.strip()
    ],
    allow_credentials=True,  # Allow cookies or other browser credentials.
    allow_methods=["*"],  # Allow GET, POST, PATCH, DELETE, and other HTTP methods.
    allow_headers=[
        "*"
    ],  # Allow request headers such as Authorization and Content-Type.
)

app.include_router(auth_router, prefix=get_settings().API_V1_PREFIX)
app.include_router(learning_router, prefix=get_settings().API_V1_PREFIX)
app.include_router(classroom_router, prefix=get_settings().API_V1_PREFIX)
app.include_router(dashboard_router, prefix=get_settings().API_V1_PREFIX)
app.include_router(planner_router, prefix=get_settings().API_V1_PREFIX)
app.include_router(practice_router, prefix=get_settings().API_V1_PREFIX)


@app.get("/health/live", response_model=ApiResponse[HealthData])
def health_live() -> dict[str, object]:
    return success_response({"status": "ok"}, 200)


@app.get("/health/ready", response_model=ApiResponse[HealthData])
def health_ready() -> dict[str, object]:
    return success_response({"status": "ready"}, 200)


@app.get("/", response_model=ApiResponse[RootData])
def root() -> dict[str, object]:
    return success_response({"message": "Gurukul backend is running"}, 200)


@app.get("/test/root", response_model=ApiResponse[RootData])
def test_root() -> dict[str, object]:
    return success_response({"message": "Gurukul backend test route is working"}, 200)


@app.get("/Prod-test-prep", response_model=ApiResponse[RootData], name="Prod-test-prep")
def prod_test_prep() -> dict[str, object]:
    return success_response({"message": "Prod-test-prep route is working"}, 200)


def main() -> None:
    # Keep the `gurukul-be` command configured in pyproject.toml working.
    import uvicorn

    uvicorn.run("gurukul_be.main:app", host="127.0.0.1", port=8000, reload=True)
