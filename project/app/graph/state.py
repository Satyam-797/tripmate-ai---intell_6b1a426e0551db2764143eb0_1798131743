"""LangGraph shared state definition for travel planning."""

import operator
from typing import Annotated, Any, TypedDict


class TravelState(TypedDict, total=False):
    """Shared state passed between LangGraph agents."""

    request: dict[str, Any]
    flights: list[dict[str, Any]]
    hotels: list[dict[str, Any]]
    itinerary: list[dict[str, Any]]
    budget_breakdown: dict[str, Any]
    summary: str
    demo_flags: Annotated[list[bool], operator.add]
    warnings: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
