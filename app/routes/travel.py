"""FastAPI routes for travel planning."""

import uuid
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.database.connection import get_checkpointer
from app.graph.workflow import build_travel_graph
from app.models.schemas import (
    BudgetBreakdown,
    ExternalSearchLinks,
    TravelPlanResponse,
    TravelRequest,
)
from app.services.aviation_service import search_airports

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _determine_mode(demo_flags: list[bool]) -> str:
    if not demo_flags or all(demo_flags):
        return "demo"
    if any(demo_flags):
        return "partial_demo"
    return "live"


def build_external_search_links(req: dict[str, Any]) -> ExternalSearchLinks:
    """Construct dynamic external Google Flights and Hotel search URLs from trip inputs."""
    origin = (req.get("origin_iata") or req.get("origin") or "").strip()
    destination = (req.get("destination_iata") or req.get("destination") or "").strip()
    dest_city = (req.get("destination") or destination).split("(")[0].strip()
    start_date = str(req.get("start_date") or "").strip()
    end_date = str(req.get("end_date") or "").strip()
    trip_type = req.get("trip_type", "round_trip")
    travelers = int(req.get("travelers") or 1)

    flights_url: str | None = None
    if origin and destination and start_date:
        if trip_type == "round_trip" and end_date:
            flight_query = f"Flights from {origin} to {destination} on {start_date} through {end_date}"
        else:
            flight_query = f"Flights from {origin} to {destination} on {start_date}"
        flights_url = f"https://www.google.com/travel/flights?{urlencode({'q': flight_query})}"

    hotels_url: str | None = None
    if dest_city and start_date and end_date:
        hotel_params = {
            "q": f"Hotels in {dest_city}",
            "checkin": start_date,
            "checkout": end_date,
            "adults": travelers,
        }
        hotels_url = f"https://www.google.com/travel/hotels?{urlencode(hotel_params)}"

    return ExternalSearchLinks(
        flights_search_url=flights_url,
        hotels_search_url=hotels_url,
    )


def _state_to_response(thread_id: str, state: dict[str, Any]) -> TravelPlanResponse:
    req = state.get("request", {})
    demo_flags = state.get("demo_flags", [])
    budget_data = state.get("budget_breakdown") or {
        "currency": req.get("currency", "USD"),
    }
    return TravelPlanResponse(
        thread_id=thread_id,
        mode=_determine_mode(demo_flags),
        origin=req.get("origin", ""),
        destination=req.get("destination", ""),
        start_date=str(req.get("start_date")) if req.get("start_date") else None,
        end_date=str(req.get("end_date")) if req.get("end_date") else None,
        travelers=int(req.get("travelers") or 1),
        summary=state.get("summary", ""),
        flights=state.get("flights", []),
        hotels=state.get("hotels", []),
        itinerary=state.get("itinerary", []),
        budget_breakdown=BudgetBreakdown(**budget_data),
        external_links=build_external_search_links(req),
        warnings=state.get("warnings", []),
        errors=state.get("errors", []),
    )


@router.get("/", response_class=HTMLResponse)
async def home(request: Request) -> HTMLResponse:
    """Serve the main TripMate AI web page."""
    return templates.TemplateResponse(request, "index.html")


@router.get("/api/airports")
async def autocomplete_airports(q: str = Query(default="", max_length=100)) -> dict[str, Any]:
    """Return matching airport/city suggestions for autocomplete."""
    return {"results": search_airports(q)}


@router.post("/api/plan", response_model=TravelPlanResponse)
async def create_travel_plan(payload: TravelRequest) -> TravelPlanResponse:
    """Generate a personalised travel plan using the LangGraph multi-agent workflow."""
    thread_id = payload.thread_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    request_dict = payload.model_dump(mode="json")

    async with get_checkpointer() as checkpointer:
        graph = build_travel_graph(checkpointer=checkpointer)
        result = await graph.ainvoke({"request": request_dict}, config=config)

    return _state_to_response(thread_id, result)


@router.get("/api/plan/{thread_id}", response_model=TravelPlanResponse)
async def get_travel_plan(thread_id: str) -> TravelPlanResponse:
    """Retrieve a previously generated travel plan by thread ID."""
    config = {"configurable": {"thread_id": thread_id}}

    async with get_checkpointer() as checkpointer:
        graph = build_travel_graph(checkpointer=checkpointer)
        snapshot = await graph.aget_state(config)

    if not snapshot or not snapshot.values:
        raise HTTPException(status_code=404, detail=f"No travel plan found for thread_id '{thread_id}'.")

    return _state_to_response(thread_id, snapshot.values)
