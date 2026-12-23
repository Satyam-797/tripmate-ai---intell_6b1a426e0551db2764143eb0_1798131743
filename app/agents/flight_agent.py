"""Flight search and recommendation agent."""

import logging
from typing import Any

from app.graph.state import TravelState
from app.services.flight_provider import FlightProviderService

logger = logging.getLogger(__name__)


async def flight_research_node(state: TravelState) -> dict[str, Any]:
    """Research flight offers or schedules via the configured flight provider adapter."""
    req = state["request"]
    service = FlightProviderService()
    try:
        origin_query = req.get("origin_iata") or req["origin"]
        dest_query = req.get("destination_iata") or req["destination"]
        flights, is_demo, warning = await service.search_flights(
            origin=origin_query,
            destination=dest_query,
            departure_date=str(req["start_date"]),
            return_date=str(req["end_date"]) if req.get("end_date") else None,
            travelers=int(req.get("travelers", 1)),
            cabin_class=str(req.get("cabin_class", "economy")),
            trip_type=str(req.get("trip_type", "round_trip")),
            currency=req.get("currency"),
        )
        warnings = [warning] if warning else []
        return {
            "flights": flights,
            "demo_flags": [is_demo],
            "warnings": warnings,
        }
    except Exception as exc:
        logger.error("Flight agent failed: %s", exc)
        return {
            "flights": [],
            "demo_flags": [True],
            "errors": ["Flight research encountered an unexpected provider error."],
        }
