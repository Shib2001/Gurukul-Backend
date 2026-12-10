import logging
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
from pydantic import ValidationError

from gurukul_be.core.config import Settings, get_settings
from gurukul_be.schemas.internal_ai import (
    AIChatRunRequest,
    AIChatRunResponse,
    AIErrorResponse,
    AISpeechRequest,
)

logger = logging.getLogger(__name__)


async def get_ai_http_client() -> AsyncIterator[httpx.AsyncClient]:
    settings = get_settings()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.AI_SERVICE_TIMEOUT_SECONDS)
    ) as client:
        yield client


class AIServiceError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "AI_PROVIDER_UNAVAILABLE",
        status_code: int = 503,
        retryable: bool = True,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable
        self.request_id = request_id


async def run_ai_chat(
    request: AIChatRunRequest,
    client: httpx.AsyncClient,
    settings: Settings | None = None,
) -> AIChatRunResponse:
    service_settings = settings or get_settings()
    try:
        response = await client.post(
            f"{service_settings.AI_SERVICE_URL.rstrip('/')}/internal/v1/chat/runs",
            headers={
                "Authorization": f"Bearer {service_settings.AI_SERVICE_AUTH_KEY}",
                "X-Request-ID": request.request_id,
                "Idempotency-Key": request.idempotency_key,
            },
            json=request.model_dump(mode="json"),
            timeout=httpx.Timeout(service_settings.AI_SERVICE_TIMEOUT_SECONDS),
        )
    except httpx.TimeoutException as error:
        raise AIServiceError(
            "The AI service timed out",
            code="AI_PROVIDER_TIMEOUT",
            status_code=504,
            request_id=request.request_id,
        ) from error
    except httpx.RequestError as error:
        raise AIServiceError(
            "The AI service is unavailable",
            request_id=request.request_id,
        ) from error

    if response.is_error:
        try:
            error_response = AIErrorResponse.model_validate(response.json())
        except (ValueError, ValidationError):
            logger.error(
                "AI service returned an unrecognized error response "
                "(request_id=%s, status_code=%s, content_type=%s, body_bytes=%s)",
                request.request_id,
                response.status_code,
                response.headers.get("content-type", "unknown"),
                len(response.content),
            )
            raise AIServiceError(
                "The AI service returned an invalid error response",
                code="AI_INTERNAL_ERROR",
                status_code=502,
                retryable=False,
                request_id=request.request_id,
            ) from None
        raise AIServiceError(
            error_response.error.message,
            code=error_response.error.code,
            status_code=response.status_code,
            retryable=error_response.error.retryable,
            request_id=error_response.error.request_id or request.request_id,
        )

    try:
        return AIChatRunResponse.model_validate(response.json())
    except (ValueError, ValidationError) as error:
        if isinstance(error, ValidationError):
            issues = [
                f"{'.'.join(str(part) for part in issue['loc']) or '<root>'}:"
                f"{issue['type']}"
                for issue in error.errors(include_input=False)
            ]
            diagnostic = ", ".join(issues)
        else:
            diagnostic = "response body is not valid JSON"
        logger.error(
            "AI service returned an invalid success response "
            "(request_id=%s, status_code=%s, diagnostic=%s)",
            request.request_id,
            response.status_code,
            diagnostic,
        )
        raise AIServiceError(
            "The AI service returned an invalid response",
            code="AI_INTERNAL_ERROR",
            status_code=502,
            retryable=False,
            request_id=request.request_id,
        ) from error


async def create_chat_run(request: AIChatRunRequest) -> AIChatRunResponse:
    settings = get_settings()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(settings.AI_SERVICE_TIMEOUT_SECONDS)
    ) as client:
        return await run_ai_chat(request, client, settings)


async def run_ai_speech(
    text: str,
    client: httpx.AsyncClient,
    settings: Settings | None = None,
) -> bytes:
    service_settings = settings or get_settings()
    request_id = str(uuid4())
    request = AISpeechRequest(text=text)
    try:
        response = await client.post(
            f"{service_settings.AI_SERVICE_URL.rstrip('/')}/internal/v1/audio/speech",
            headers={
                "Authorization": f"Bearer {service_settings.AI_SERVICE_AUTH_KEY}",
                "X-Request-ID": request_id,
            },
            json=request.model_dump(mode="json"),
            timeout=httpx.Timeout(service_settings.AI_SPEECH_TIMEOUT_SECONDS),
        )
    except httpx.TimeoutException as error:
        raise AIServiceError(
            "The AI speech service timed out",
            code="AI_PROVIDER_TIMEOUT",
            status_code=504,
            request_id=request_id,
        ) from error
    except httpx.RequestError as error:
        raise AIServiceError(
            "The AI speech service is unavailable",
            request_id=request_id,
        ) from error

    if response.is_error:
        try:
            error_response = AIErrorResponse.model_validate(response.json())
        except (ValueError, ValidationError):
            logger.error(
                "AI speech service returned an unrecognized error response "
                "(request_id=%s, status_code=%s, content_type=%s, body_bytes=%s)",
                request_id,
                response.status_code,
                response.headers.get("content-type", "unknown"),
                len(response.content),
            )
            raise AIServiceError(
                "The AI speech service returned an invalid error response",
                code="AI_INTERNAL_ERROR",
                status_code=502,
                retryable=False,
                request_id=request_id,
            ) from None
        raise AIServiceError(
            error_response.error.message,
            code=error_response.error.code,
            status_code=response.status_code,
            retryable=error_response.error.retryable,
            request_id=error_response.error.request_id or request_id,
        )

    content_type = response.headers.get("content-type", "").split(";")[0]
    if content_type != "audio/mpeg" or not response.content:
        logger.error(
            "AI speech service returned an invalid audio response "
            "(request_id=%s, status_code=%s, content_type=%s, body_bytes=%s)",
            request_id,
            response.status_code,
            content_type or "missing",
            len(response.content),
        )
        raise AIServiceError(
            "The AI speech service returned an invalid audio response",
            code="AI_INTERNAL_ERROR",
            status_code=502,
            retryable=False,
            request_id=request_id,
        )
    if len(response.content) > 20 * 1024 * 1024:
        raise AIServiceError(
            "The generated audio exceeds the supported size",
            code="AI_INTERNAL_ERROR",
            status_code=502,
            retryable=False,
            request_id=request_id,
        )
    return response.content
