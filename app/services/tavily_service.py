"""Tavily Search API client service with demo-mode fallback."""

import logging
import re
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

TAVILY_SEARCH_URL = "https://api.tavily.com/search"


def clean_markdown_text(text: str, max_len: int = 350) -> str:
    """Strip Markdown syntax, table pipes, and excessive whitespace."""
    if not text:
        return ""
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    cleaned = re.sub(r"[#*_`>|~]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


class TavilyService:
    """Async client for Tavily web search."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        key = self.settings.tavily_api_key.strip()
        return bool(key) and key != "your_tavily_api_key_here"

    async def search_hotels(
        self,
        destination: str,
        start_date: str,
        end_date: str,
        budget: float,
        currency: str,
        max_results: int = 5,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        """Return (search_results, is_demo, warning)."""
        if not self.is_configured():
            return (
                self._demo_hotels(destination),
                True,
                "TAVILY_API_KEY not configured; returning clearly labelled demo hotel data.",
            )

        query = (
            f"best hotels in {destination} from {start_date} to {end_date} "
            f"within {budget} {currency} total budget"
        )
        payload = {
            "api_key": self.settings.tavily_api_key,
            "query": query,
            "search_depth": "basic",
            "max_results": max_results,
        }

        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(TAVILY_SEARCH_URL, json=payload)
                resp.raise_for_status()
                data = resp.json()

            raw_results = data.get("results", []) or []
            if not raw_results:
                return (
                    self._demo_hotels(destination),
                    True,
                    "Tavily returned no hotel results; returning demo hotel estimates.",
                )

            results = [
                {
                    "title": clean_markdown_text(item.get("title", "Hotel Result"), max_len=120),
                    "url": item.get("url"),
                    "content": clean_markdown_text(item.get("content", ""), max_len=350),
                    "is_estimate": False,
                }
                for item in raw_results[:max_results]
            ]
            return results, False, None
        except Exception as exc:
            logger.warning("Tavily request failed (%s); using demo fallback.", exc)
            return (
                self._demo_hotels(destination),
                True,
                f"Tavily unavailable ({exc}); returning clearly labelled demo hotel data.",
            )

    @staticmethod
    def _demo_hotels(destination: str) -> list[dict[str, Any]]:
        return [
            {
                "title": f"Central Stay {destination}",
                "url": None,
                "content": f"DEMO MODE: Sample mid-range hotel in central {destination}.",
                "is_estimate": True,
            },
            {
                "title": f"Harbor View {destination}",
                "url": None,
                "content": f"DEMO MODE: Sample budget-friendly accommodation in {destination}.",
                "is_estimate": True,
            },
        ]
