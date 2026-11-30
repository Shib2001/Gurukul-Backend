from typing import Any

import httpx

from gurukul_be.core.config import get_settings


class AIServiceError(RuntimeError):
    pass


async def create_chat_run(payload: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            response = await client.post(
                f"{settings.AI_SERVICE_URL.rstrip('/')}/internal/v1/chat/runs",
                headers={
                    "X-AI-Service-Key": settings.AI_SERVICE_AUTH_KEY,
                    "Idempotency-Key": str(payload["idempotency_key"]),
                },
                json=payload,
            )
            response.raise_for_status()
            result = response.json()
            if not isinstance(result, dict):
                raise AIServiceError("Invalid AI service response")
            return result
    except (httpx.HTTPError, ValueError) as error:
        raise AIServiceError("AI service is unavailable") from error
