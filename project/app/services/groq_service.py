"""Groq LLM client service with structured JSON output parsing."""

import asyncio
import json
import logging
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq
from pydantic import BaseModel

from app.config import get_settings

logger = logging.getLogger(__name__)


class GroqService:
    """Reusable async wrapper around Groq LLM via LangChain."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        key = self.settings.groq_api_key.strip()
        return bool(key) and key != "your_groq_api_key_here"

    def _get_client(self, temperature: float = 0.2) -> ChatGroq:
        if not self.is_configured():
            raise RuntimeError("GROQ_API_KEY is not configured.")
        return ChatGroq(
            api_key=self.settings.groq_api_key,
            model=self.settings.groq_model,
            temperature=temperature,
        )

    @staticmethod
    def _extract_json(raw_text: str) -> dict[str, Any]:
        """Parse JSON from LLM output, stripping optional markdown fences."""
        cleaned = raw_text.strip()
        fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
        if fence_match:
            cleaned = fence_match.group(1).strip()
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("Expected a JSON object from Groq response.")
        return parsed

    @staticmethod
    def _is_rate_limit_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return "429" in msg or "rate limit" in msg or "tokens per minute" in msg

    @staticmethod
    def _extract_retry_after(exc: Exception) -> float | None:
        resp = getattr(exc, "response", None)
        if resp is not None:
            headers = getattr(resp, "headers", {}) or {}
            ra = headers.get("retry-after") or headers.get("Retry-After")
            if ra:
                try:
                    return float(ra)
                except ValueError:
                    pass
        match = re.search(r"try again in\s+(\d+(?:\.\d+)?)s", str(exc), re.IGNORECASE)
        if match:
            return float(match.group(1))
        return None

    async def generate_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: type[BaseModel],
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> BaseModel:
        """Invoke Groq LLM with Pydantic structured output and controlled 429 backoff."""
        client = self._get_client(temperature=temperature).with_structured_output(schema)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                result = await client.ainvoke(messages)
                if isinstance(result, schema):
                    return result
                return schema.model_validate(result)
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Groq structured output attempt %d/%d failed: %s",
                    attempt + 1,
                    max_retries + 1,
                    exc,
                )
                if attempt < max_retries and self._is_rate_limit_error(exc):
                    delay = self._extract_retry_after(exc) or (1.5 * (2**attempt))
                    await asyncio.sleep(min(delay, 10.0))
        raise RuntimeError(f"Groq structured output failed after {max_retries + 1} attempts: {last_exc}") from last_exc

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Invoke Groq LLM and parse a JSON object response."""
        client = self._get_client(temperature=temperature)
        messages = [
            SystemMessage(content=f"{system_prompt}\n\nRespond ONLY with a valid JSON object."),
            HumanMessage(content=user_prompt),
        ]
        try:
            response = await client.ainvoke(messages)
            content = response.content if isinstance(response.content, str) else str(response.content)
            return self._extract_json(content)
        except json.JSONDecodeError as exc:
            logger.error("Failed to parse JSON from Groq response: %s", exc)
            raise ValueError(f"Invalid JSON from Groq LLM: {exc}") from exc
        except Exception as exc:
            logger.error("Groq API call failed: %s", exc)
            raise RuntimeError(f"Groq API call failed: {exc}") from exc
