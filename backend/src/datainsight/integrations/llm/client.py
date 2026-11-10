"""Small OpenAI-compatible gateway; never exposes upstream exception bodies."""

from __future__ import annotations

import json
import logging
import time
from typing import Any
from urllib.parse import urlsplit

import httpx
from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError

from datainsight.core.config import Settings, get_settings

log = logging.getLogger("datainsight.llm")


class ModelUnavailable(RuntimeError):
    """Public, credential-free model failure category."""


class ModelGateway:
    def __init__(self, settings: Settings | None = None, model: str | None = None) -> None:
        self.settings = settings or get_settings()
        self.model = (model or "").strip() or self.settings.openai_model
        s = self.settings
        parsed = urlsplit(s.openai_base_url)
        if (
            not s.openai_api_key.strip()
            or not self.model.strip()
            or s.openai_api_key.startswith("replace-with")
            or s.openai_model.startswith("replace-with")
        ):
            raise ModelUnavailable("MODEL_NOT_CONFIGURED")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ModelUnavailable("MODEL_CONFIGURATION_INVALID")
        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ModelUnavailable("MODEL_CONFIGURATION_INVALID")
        if s.llm_provider != "openai-compatible":
            raise ModelUnavailable("MODEL_PROVIDER_UNSUPPORTED")
        self.client = AsyncOpenAI(
            api_key=s.openai_api_key,
            base_url=s.openai_base_url,
            timeout=s.llm_timeout,
            # The SDK's own retry would silently double our per-call timeout and break
            # the agent/total budget accounting; retries are ours to make, bounded.
            max_retries=0,
            http_client=httpx.AsyncClient(trust_env=False, timeout=s.llm_timeout),
        )

    async def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        started = time.monotonic()
        size = len(json.dumps(messages, ensure_ascii=False)) + len(json.dumps(tools))
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                max_completion_tokens=1200,
            )
            if not response.choices:
                raise ModelUnavailable("MODEL_RESPONSE_INVALID")
            message = response.choices[0].message.model_dump(exclude_none=True)
            if not message.get("tool_calls") and not message.get("content"):
                raise ModelUnavailable("MODEL_RESPONSE_INVALID")
            log.info(
                "model_call status=completed elapsed_ms=%d payload_chars=%d tool_calls=%d",
                int((time.monotonic() - started) * 1000),
                size,
                len(message.get("tool_calls") or []),
            )
            return message
        except ModelUnavailable:
            raise
        except (APITimeoutError, TimeoutError):
            log.warning(
                "model_call status=unavailable code=MODEL_TIMEOUT elapsed_ms=%d payload_chars=%d",
                int((time.monotonic() - started) * 1000),
                size,
            )
            raise ModelUnavailable("MODEL_TIMEOUT") from None
        except RateLimitError:
            log.warning("model_call status=unavailable code=MODEL_RATE_LIMITED")
            raise ModelUnavailable("MODEL_RATE_LIMITED") from None
        except APIStatusError:
            log.warning("model_call status=unavailable code=MODEL_SERVICE_ERROR")
            raise ModelUnavailable("MODEL_SERVICE_ERROR") from None
        except APIConnectionError:
            log.warning(
                "model_call status=unavailable code=MODEL_CONNECTION_FAILED elapsed_ms=%d",
                int((time.monotonic() - started) * 1000),
            )
            raise ModelUnavailable("MODEL_CONNECTION_FAILED") from None
        except Exception:
            log.warning("model_call status=unavailable")
            raise ModelUnavailable("MODEL_UNAVAILABLE") from None

    async def close(self) -> None:
        await self.client.close()
