"""Hotel search and recommendation agent with provenance and URL validation."""

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.graph.state import TravelState
from app.models.schemas import HotelOption
from app.services.groq_service import GroqService
from app.services.hotel_provider import HotelProviderService
from app.services.tavily_service import TavilyService, clean_markdown_text

logger = logging.getLogger(__name__)


class _ExtractedHotels(BaseModel):
    """Structured output schema for Groq hotel extraction."""

    hotels: list[HotelOption] = Field(default_factory=list)


def is_valid_http_url(url: str | None) -> bool:
    """Validate that a URL is an http/https URL with a valid network location."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def extract_source_name(url: str | None) -> str | None:
    """Extract clean domain name from a validated URL."""
    if not is_valid_http_url(url):
        return None
    netloc = urlparse(url.strip()).netloc.lower()
    return netloc[4:] if netloc.startswith("www.") else netloc


def is_generic_travel_article(name: str, url: str | None) -> bool:
    """Detect generic roundup articles, blogs, or city-wide directory pages rather than individual properties."""
    lowered_name = (name or "").lower()
    if re.search(
        r"\b(top|best)\s+\d+\b|\b\d+\s+best\b|\bbest hotels\b|\bbudget hotels\b|\bcheap hotels\b|\bluxury hotels\b|\bwhere to stay\b|\bhotel guide\b|\bplaces to stay\b",
        lowered_name,
    ):
        return True
    if url:
        lowered_url = url.lower()
        generic_patterns = (
            "/best-hotels",
            "/top-hotels",
            "/budget-hotels",
            "/cheap-hotels",
            "/luxury-hotels",
            "/where-to-stay",
            "/hotels-in-",
            "/blog/",
            "/guides/",
            "tripadvisor.",
            "traveloka.",
            "skyscanner.",
            "kayak.",
            "trivago.",
            "booking.com/city/",
            "booking.com/searchresults",
            "agoda.com/city/",
            "makemytrip.com/hotels/",
            "goibibo.com/hotels/",
            "lonelyplanet.com/",
            "cntraveller.",
        )
        if any(pat in lowered_url for pat in generic_patterns):
            return True
    return False


def _normalize_hotels(
    raw_hotels: list[HotelOption],
    start_date: str,
    end_date: str,
    retrieved_at: str,
    is_demo: bool = True,
    source_checked: bool = False,
) -> list[dict[str, Any]]:
    """Deduplicate, validate URLs, and normalize hotel records without inventing fields."""
    seen_names: set[str] = set()
    seen_urls: set[str] = set()
    normalized: list[dict[str, Any]] = []
    date_note = (
        f"General hotel research for {start_date} to {end_date} — "
        "availability and rates not verified by a booking provider."
    )

    for h in raw_hotels:
        name = clean_markdown_text(h.name, max_len=100)
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())

        valid_url = h.source_url.strip() if is_valid_http_url(h.source_url) else None
        if valid_url and valid_url in seen_urls:
            # Avoid assigning one generic source URL to multiple hotels
            valid_url = None
        if valid_url:
            seen_urls.add(valid_url)

        generic_article = is_generic_travel_article(name, valid_url)
        if generic_article:
            # Reject generic hotel-list articles, city guides, and aggregator pages
            continue

        source_name = extract_source_name(valid_url)
        has_supporting_details = bool(h.summary or h.location)
        # Tavily search snippets alone, generic articles, or demo data must never be marked Source verified
        verification_status = (
            "Source verified"
            if (not is_demo and source_checked and not generic_article and valid_url and has_supporting_details)
            else "Unverified search result"
        )

        # Only keep ratings/prices when non-generic and explicitly supported
        star_rating = None if generic_article else (h.star_rating.strip() if h.star_rating else None)
        guest_rating = None if generic_article else (h.guest_rating.strip() if h.guest_rating else None)
        price = None if (generic_article or h.estimated_price_per_night is None or h.estimated_price_per_night <= 0) else h.estimated_price_per_night
        currency = h.currency.upper().strip() if (price is not None and h.currency) else None

        validated = HotelOption(
            name=name,
            location=clean_markdown_text(h.location or "", max_len=80) or None,
            star_rating=star_rating,
            guest_rating=guest_rating,
            estimated_price_per_night=price,
            currency=currency,
            provider="demo" if is_demo else "tavily",
            source_name=source_name,
            source_url=valid_url,
            summary=clean_markdown_text(h.summary or "", max_len=240) or None,
            data_origin="demo_fallback" if is_demo else "web_research",
            verification_status=verification_status,
            retrieved_at=retrieved_at,
            price_verified=False,
            availability_verified=False,
            availability_note=date_note,
            is_estimate=True,
        )
        normalized.append(validated.model_dump())

    # Sort verified hotels first, then properties with valid source URLs
    order = {"Booking availability verified": 0, "Source verified": 1, "Unverified search result": 2}
    normalized.sort(key=lambda item: (order.get(item["verification_status"], 2), 0 if item.get("source_url") else 1))
    return normalized


def _fallback_from_tavily(
    raw_results: list[dict[str, Any]],
    destination: str,
    start_date: str,
    end_date: str,
    retrieved_at: str,
    is_demo: bool = True,
) -> list[dict[str, Any]]:
    """Convert cleaned Tavily results into normalized HotelOption dicts."""
    candidates = [
        HotelOption(
            name=item.get("title") or f"Hotel in {destination}",
            location=None,
            source_url=item.get("url"),
            summary=item.get("content") or None,
            is_estimate=True,
        )
        for item in raw_results
    ]
    return _normalize_hotels(candidates, start_date, end_date, retrieved_at, is_demo=is_demo)


async def hotel_research_node(state: TravelState) -> dict[str, Any]:
    """Research date-specific hotel inventory when configured, plus Tavily supplementary research."""
    req = state["request"]
    destination = req["destination"]
    dest_query = req.get("destination_iata") or destination
    start_date = str(req["start_date"])
    end_date = str(req["end_date"])
    guests = int(req.get("travelers", 2))
    currency = req.get("currency", "USD")
    retrieved_at = datetime.now(timezone.utc).isoformat()

    provider_service = HotelProviderService()
    tavily = TavilyService()
    groq = GroqService()
    warnings: list[str] = []

    try:
        inventory_hotels, inv_warning = await provider_service.search_inventory(
            destination=dest_query,
            check_in=start_date,
            check_out=end_date,
            guests=guests,
            currency=currency,
        )
        if inv_warning:
            warnings.append(inv_warning)
        if inventory_hotels:
            return {
                "hotels": inventory_hotels,
                "demo_flags": [False],
                "warnings": warnings,
            }

        raw_results, is_demo, warning = await tavily.search_hotels(
            destination=destination,
            start_date=start_date,
            end_date=end_date,
            budget=float(req["budget"]),
            currency=currency,
        )
        if warning:
            warnings.append(warning)

        if not is_demo and groq.is_configured():
            compact_results = [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url"),
                    "snippet": clean_markdown_text(r.get("content", ""), max_len=280),
                }
                for r in raw_results[:5]
            ]
            system_prompt = (
                "Extract individual hotel property records from the search results. "
                "Do not extract roundup article titles like '10 Best Hotels'. "
                "Never invent missing details, star ratings, guest ratings, or nightly prices. "
                "Leave unknown location, star_rating, guest_rating, estimated_price_per_night, and currency as null. "
                "Preserve the exact currency mentioned in the source (e.g. INR, EUR, USD); "
                "never convert or label another currency as INR. "
                "Write a clean, plain-text short summary without Markdown."
            )
            user_prompt = (
                f"Destination: {destination}\n"
                f"Requested dates: {start_date} to {end_date}\n"
                f"Search results: {compact_results}"
            )
            try:
                parsed = await groq.generate_structured(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema=_ExtractedHotels,
                    temperature=0.1,
                    max_retries=2,
                )
                hotels = _normalize_hotels(parsed.hotels, start_date, end_date, retrieved_at)
                if hotels:
                    return {
                        "hotels": hotels,
                        "demo_flags": [False],
                        "warnings": warnings,
                    }
            except Exception as exc:
                logger.warning("Groq structured hotel extraction failed: %s", exc)

        hotels = _fallback_from_tavily(raw_results, destination, start_date, end_date, retrieved_at, is_demo=is_demo)
        if not hotels and not is_demo:
            warnings.append("No specific hotel properties could be identified. Live availability and pricing are unavailable.")
        return {
            "hotels": hotels,
            "demo_flags": [is_demo],
            "warnings": warnings,
        }
    except Exception as exc:
        logger.error("Hotel agent failed: %s", exc)
        return {
            "hotels": [],
            "demo_flags": [True],
            "errors": ["Hotel research encountered an unexpected issue."],
        }
