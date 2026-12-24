"""Final travel plan synthesis and deterministic budget calculation agent."""

import logging
from datetime import date
from typing import Any

from pydantic import BaseModel

from app.graph.state import TravelState
from app.services.groq_service import GroqService

logger = logging.getLogger(__name__)


class _SummaryOutput(BaseModel):
    """Compact structured output for final trip summary."""

    summary: str


def _calculate_budget(state: TravelState) -> dict[str, Any]:
    """Separate user-provided budget from actual sourced expenses without inventing figures."""
    req = state["request"]
    start = date.fromisoformat(str(req["start_date"]))
    end = date.fromisoformat(str(req["end_date"]))
    nights = max(1, (end - start).days)
    user_budget = float(req["budget"])
    currency = (req.get("currency") or "USD").upper()

    # Include only genuinely verified hotel prices in Sourced Costs; exclude unverified estimates
    verified_hotel_stays: list[float] = []
    for h in state.get("hotels") or []:
        if h.get("price_verified") is not True:
            continue
        if (h.get("currency") or "").upper() != currency:
            continue
        if h.get("total_stay_price") is not None:
            verified_hotel_stays.append(float(h["total_stay_price"]))
        elif h.get("estimated_price_per_night") is not None:
            verified_hotel_stays.append(float(h["estimated_price_per_night"]) * nights)

    accommodation: float | None = (
        round(sum(verified_hotel_stays) / len(verified_hotel_stays), 2)
        if verified_hotel_stays
        else None
    )

    # Include verified flight offer price in transport only for live_api non-estimate offers
    verified_flight_prices = [
        float(f["total_price"])
        for f in (state.get("flights") or [])
        if f.get("data_origin") == "live_api"
        and f.get("is_estimate") is False
        and f.get("verification_status") in ("provider_verified", "price_revalidated")
        and f.get("total_price") is not None
        and (f.get("currency") or "").upper() == currency
    ]
    transport: float | None = round(min(verified_flight_prices), 2) if verified_flight_prices else None
    food: float | None = None

    activity_costs = [
        float(act["estimated_cost"])
        for day in (state.get("itinerary") or [])
        for act in (day.get("activities") or [])
        if act.get("estimated_cost") is not None
    ]
    activities: float | None = round(sum(activity_costs), 2) if activity_costs else None

    sourced_parts = [v for v in (accommodation, transport, food, activities) if v is not None]
    total_estimated: float | None = round(sum(sourced_parts), 2) if sourced_parts else None
    within_budget: bool | None = (
        total_estimated <= user_budget if total_estimated is not None else None
    )

    return {
        "user_budget": user_budget,
        "accommodation": accommodation,
        "transport": transport,
        "food": food,
        "activities": activities,
        "total_estimated": total_estimated,
        "currency": currency,
        "within_budget": within_budget,
        "is_estimate": True,
        "note": (
            f"User target budget: {user_budget} {currency} across {nights} night(s). "
            "Unavailable category prices are reported as Not available instead of being fabricated."
        ),
    }


async def final_response_node(state: TravelState) -> dict[str, Any]:
    """Combine agent outputs, calculate budget deterministically, and produce final summary."""
    req = state["request"]
    budget_breakdown = _calculate_budget(state)
    groq = GroqService()
    cur = budget_breakdown["currency"]

    fallback_summary = (
        f"Suggested travel plan for {req['destination']} from {req['start_date']} "
        f"to {req['end_date']} for {req.get('travelers', 1)} traveler(s). "
        f"Target budget: {budget_breakdown['user_budget']} {cur}."
    )

    if not groq.is_configured():
        return {
            "budget_breakdown": budget_breakdown,
            "summary": f"DEMO MODE: {fallback_summary}",
            "demo_flags": [True],
        }

    system_prompt = (
        "Write a concise 2-3 sentence travel plan overview in plain text. "
        "Preserve the exact currency code provided. "
        "Do not invent confirmed bookings, hotel amenities, or live ticket prices."
    )
    user_prompt = (
        f"Origin: {req['origin']}, Destination: {req['destination']}, "
        f"Dates: {req['start_date']} to {req['end_date']}, "
        f"Travelers: {req.get('travelers', 1)}, "
        f"Target Budget: {budget_breakdown['user_budget']} {cur}, "
        f"Matching flights: {len(state.get('flights', []))}, "
        f"Hotel leads: {len(state.get('hotels', []))}, "
        f"Itinerary days: {len(state.get('itinerary', []))}."
    )

    try:
        parsed = await groq.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=_SummaryOutput,
            temperature=0.2,
            max_retries=2,
        )
        return {
            "budget_breakdown": budget_breakdown,
            "summary": parsed.summary or fallback_summary,
            "demo_flags": [False],
        }
    except Exception as exc:
        logger.warning("Final summary generation failed (%s); using deterministic summary.", exc)
        return {
            "budget_breakdown": budget_breakdown,
            "summary": fallback_summary,
            "demo_flags": [True],
        }
