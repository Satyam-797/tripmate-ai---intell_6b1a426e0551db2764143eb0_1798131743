"""Day-by-day itinerary planning agent."""

import logging
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from app.graph.state import TravelState
from app.models.schemas import DayItinerary
from app.services.groq_service import GroqService

logger = logging.getLogger(__name__)


class _ItineraryOutput(BaseModel):
    """Structured output schema for itinerary generation."""

    itinerary: list[DayItinerary] = Field(default_factory=list)


DESTINATION_HIGHLIGHTS: dict[str, list[tuple[str, str]]] = {
    "mumbai": [
        ("Gateway of India & Colaba Causeway", "Walk along the waterfront at Apollo Bunder and browse Colaba's street markets."),
        ("Kala Ghoda & Fort Heritage Precinct", "Explore Victorian Gothic architecture, art galleries, and Horniman Circle."),
        ("Marine Drive & Girgaon Chowpatty", "Enjoy an evening promenade along Queen's Necklace overlooking the Arabian Sea."),
        ("Bandra Bandstand & Chapel Road", "Visit Bandra Fort, seaside walkways, and Bandra's street-art lanes."),
    ],
    "goa": [
        ("Fontainhas Latin Quarter (Panjim)", "Stroll past Portuguese-era colourful facades and heritage bakeries."),
        ("Aguada Fort & Sinquerim Coast", "Visit the 17th-century coastal fort overlooking the Arabian Sea."),
        ("Anjuna & Vagator Cliffs", "Explore coastal viewpoints and local artisan stalls in North Goa."),
        ("Old Goa Basilica of Bom Jesus", "See UNESCO-listed churches and historic architecture in Old Goa."),
    ],
    "hyderabad": [
        ("Charminar & Laad Bazaar", "Explore the 16th-century monument and traditional bangle market in the Old City."),
        ("Golconda Fort", "Walk through the historic citadel, acoustic gates, and hilltop pavilions."),
        ("Hussain Sagar & Necklace Road", "Take an evening walk along the lakefront promenade."),
        ("Salar Jung Museum", "Browse one of India's largest collections of art and historical artifacts."),
    ],
    "bengaluru": [
        ("Lalbagh Botanical Garden", "Walk through the glasshouse and century-old tropical trees."),
        ("Cubbon Park & Vidhana Soudha", "Stroll the shaded avenues past Bengaluru's neoclassical civic buildings."),
        ("Basavanagudi & Gandhi Bazaar", "Explore traditional South Indian markets and heritage temples."),
        ("Indiranagar 100 Feet Road", "Discover independent cafes, bookstores, and local dining spots."),
    ],
    "delhi": [
        ("Humayun's Tomb & Sunder Nursery", "Visit the Mughal garden-tomb and adjacent landscaped heritage park."),
        ("Old Delhi & Chandni Chowk", "Walk through historic lanes near Jama Masjid and traditional spice markets."),
        ("India Gate & Kartavya Path", "Take an evening stroll along the central ceremonial boulevard."),
        ("Qutub Minar Complex", "Explore the 12th-century minaret and surrounding archaeological ruins."),
    ],
    "lucknow": [
        ("Bara Imambara & Bhool Bhulaiya", "Explore the 18th-century Awadhi monument and its architectural labyrinth."),
        ("Rumi Darwaza & Old Chowk", "Walk through the iconic gateway and traditional chikankari markets."),
        ("Hazratganj", "Stroll Lucknow's historic central boulevard and heritage bookshops."),
        ("Gomti Riverfront", "Enjoy a relaxed evening walk along the landscaped riverfront."),
    ],
}


def _clean_city_name(destination: str) -> str:
    """Strip trailing IATA code like 'Mumbai (BOM)' -> 'Mumbai' for readable itinerary text."""
    text = (destination or "").strip()
    if "(" in text and text.endswith(")"):
        return text.rsplit("(", 1)[0].strip() or text
    return text


def _is_test_or_demo_flight(flight: dict[str, Any]) -> bool:
    """Return True if a flight record is test/demo/estimated and must not dictate itinerary timing."""
    if flight.get("data_origin") in ("test_data", "demo_fallback", "unavailable"):
        return True
    if flight.get("is_estimate") is True:
        return True
    return False


def _extract_local_date_str(ts: str | None) -> str | None:
    if not ts or not isinstance(ts, str):
        return None
    text = ts.strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            date.fromisoformat(text[:10])
            return text[:10]
        except ValueError:
            return None
    return None


def _extract_hhmm(ts: str | None) -> str | None:
    """Extract HH:MM from an ISO timestamp or HH:MM string."""
    if not ts or not isinstance(ts, str):
        return None
    text = ts.strip()
    if "T" in text:
        time_part = text.split("T", 1)[1][:5]
    elif len(text) >= 5 and text[2] == ":":
        time_part = text[:5]
    else:
        return None
    try:
        hh, mm = map(int, time_part.split(":"))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{hh:02d}:{mm:02d}"
    except ValueError:
        return None
    return None


def _hhmm_to_minutes(hhmm: str | None) -> int | None:
    if not hhmm or ":" not in hhmm:
        return None
    try:
        hh, mm = map(int, hhmm.split(":"))
        return hh * 60 + mm
    except ValueError:
        return None


def _enforce_flight_time_bounds(
    plan: list[dict[str, Any]],
    arrival_ts: str | None,
    return_departure_ts: str | None,
) -> list[dict[str, Any]]:
    """Ensure arrival day respects arrival time (including midnight crossings), last day respects departure, and days are chronological."""
    if not plan:
        return plan

    arr_hhmm = _extract_hhmm(arrival_ts)
    arr_mins = _hhmm_to_minutes(arr_hhmm)
    arr_date = _extract_local_date_str(arrival_ts)
    dep_hhmm = _extract_hhmm(return_departure_ts)
    dep_mins = _hhmm_to_minutes(dep_hhmm)

    arrival_day_idx = 0
    if arr_date:
        for i, d in enumerate(plan):
            if d.get("date") == arr_date:
                arrival_day_idx = i
                break

    for idx, day in enumerate(plan):
        acts = day.get("activities") or []
        if idx < arrival_day_idx and arr_mins is not None:
            # Flight has not arrived yet on this calendar date; keep only transit/departure items
            acts = [
                act
                for act in acts
                if any(k in (act.get("title") or "").lower() for k in ("transit", "flight", "departure"))
            ]
        elif idx == arrival_day_idx and arr_mins is not None:
            filtered = []
            for act in acts:
                t_str = str(act.get("time") or "")
                t_mins = _hhmm_to_minutes(_extract_hhmm(t_str))
                is_arrival_item = "arrival" in (act.get("title") or "").lower()
                if is_arrival_item:
                    act["time"] = arr_hhmm
                    filtered.append(act)
                elif t_mins is None or t_mins >= arr_mins + 60:
                    filtered.append(act)
            acts = filtered
        elif idx == len(plan) - 1 and dep_mins is not None:
            filtered = []
            for act in acts:
                t_str = str(act.get("time") or "")
                t_mins = _hhmm_to_minutes(_extract_hhmm(t_str))
                is_dep_item = "departure" in (act.get("title") or "").lower()
                if is_dep_item:
                    act["time"] = dep_hhmm
                    filtered.append(act)
                elif t_mins is None or t_mins <= dep_mins - 120:
                    filtered.append(act)
            acts = filtered

        # Sort chronologically while keeping unconfirmed Arrival first and unconfirmed Departure last
        def _sort_key(item: tuple[int, dict[str, Any]]) -> tuple[int, int]:
            pos, act = item
            mins = _hhmm_to_minutes(_extract_hhmm(str(act.get("time") or "")))
            if mins is not None:
                return (0, mins)
            title_lower = (act.get("title") or "").lower()
            if "arrival" in title_lower:
                return (-1, pos)
            if "departure" in title_lower:
                return (2, pos)
            return (1, pos)

        day["activities"] = [act for _, act in sorted(enumerate(acts), key=_sort_key)]

    return plan


def _trip_days(start_str: str, end_str: str) -> int:
    start = date.fromisoformat(str(start_str))
    end = date.fromisoformat(str(end_str))
    return max(1, min((end - start).days + 1, 14))


def _demo_itinerary(
    req: dict[str, Any],
    days: int,
    flights: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    start = date.fromisoformat(str(req["start_date"]))
    dest = _clean_city_name(req["destination"])
    interests = ", ".join(req.get("interests") or ["sightseeing", "local food"])
    confirmed_flights = [f for f in (flights or []) if not _is_test_or_demo_flight(f)]

    outbound_dep_time = next(
        (f.get("departure_time") for f in confirmed_flights if f.get("departure_time")),
        None,
    )
    arrival_time = next(
        (f.get("arrival_time") for f in confirmed_flights if f.get("arrival_time")),
        None,
    )
    arr_date = _extract_local_date_str(arrival_time)
    arr_hhmm = _extract_hhmm(arrival_time)
    arr_mins = _hhmm_to_minutes(arr_hhmm)
    return_dep_time = next(
        (f.get("return_departure_time") for f in confirmed_flights if f.get("return_departure_time")),
        None,
    )

    # Determine which day index the confirmed flight arrives on (handles midnight crossings)
    arrival_day_idx = 0
    if arr_date:
        offset = (date.fromisoformat(arr_date) - start).days
        if 0 <= offset < days:
            arrival_day_idx = offset

    highlights = DESTINATION_HIGHLIGHTS.get(dest.lower(), [])
    plan: list[dict[str, Any]] = []
    for i in range(days):
        day_date = (start + timedelta(days=i)).isoformat()
        if i < arrival_day_idx:
            dep_hhmm = _extract_hhmm(outbound_dep_time) or "Flexible"
            activities = [
                {
                    "time": dep_hhmm,
                    "title": f"Suggestion: Outbound Flight to {dest}",
                    "description": (
                        f"Overnight flight departing at {dep_hhmm}; scheduled to arrive in {dest} on {arr_date}."
                    ),
                    "estimated_cost": None,
                }
            ]
            theme = f"Outbound Transit to {dest}"
        elif i == arrival_day_idx:
            activities = [
                {
                    "time": arr_hhmm or arrival_time or "Flexible",
                    "title": f"Suggestion: Arrival in {dest}" + (" (unconfirmed)" if not arrival_time else ""),
                    "description": (
                        f"Scheduled flight arrival at {arr_hhmm or arrival_time} on {day_date}. Plan local transit to your stay in {dest}."
                        if arrival_time
                        else f"Flight arrival time is unconfirmed. Plan flexible local transit to your stay in {dest}."
                    ),
                    "estimated_cost": None,
                },
            ]
            # Only add an evening/day walk if arrival is unconfirmed or early enough (before 19:00)
            if arr_mins is None or arr_mins <= 19 * 60:
                if arr_mins is None:
                    evening_time = "Flexible"
                else:
                    evening_mins = max(17 * 60 + 30, arr_mins + 90)
                    evening_time = f"{evening_mins // 60:02d}:{evening_mins % 60:02d}"
                activities.append(
                    {
                        "time": evening_time,
                        "title": f"Suggestion: Evening Walk in {dest}",
                        "description": (
                            highlights[0][1]
                            if highlights
                            else f"Take an unhurried walk in a central district of {dest} (no reservation required)."
                        ),
                        "estimated_cost": None,
                    }
                )
            theme = f"Arrival & Evening in {dest}" if len(activities) > 1 else f"Late-Night Arrival in {dest}"
        elif i == days - 1:
            last_spot = highlights[-1] if highlights else (f"Central {dest}", f"Visit a local market in {dest} before departure.")
            activities = [
                {
                    "time": "09:30",
                    "title": f"Suggestion: {last_spot[0]}",
                    "description": last_spot[1],
                    "estimated_cost": None,
                },
                {
                    "time": "Flexible",
                    "title": f"Suggestion: Departure Preparation from {dest} (unconfirmed)",
                    "description": (
                        "Allow buffer time for check-out and consider arranging an airport transfer "
                        "(flight timings unconfirmed)."
                    ),
                    "estimated_cost": None,
                },
            ]
            theme = f"Departure Day in {dest}"
        else:
            spot = highlights[i % len(highlights)] if highlights else (
                f"{dest} Cultural District (Day {i + 1})",
                f"Explore historic streets, museums, or waterfront areas in {dest} based on: {interests}.",
            )
            theme = spot[0]
            activities = [
                {
                    "time": "10:00",
                    "title": f"Suggestion: {spot[0]}",
                    "description": spot[1],
                    "estimated_cost": None,
                },
                {
                    "time": "13:30",
                    "title": f"Suggestion: Midday Break in {dest}",
                    "description": f"Choose an independent local eatery near {spot[0]} (no reservation required).",
                    "estimated_cost": None,
                },
            ]

        plan.append(
            {
                "day": i + 1,
                "date": day_date,
                "theme": f"Suggested Plan: {theme}",
                "activities": activities,
            }
        )
    return _enforce_flight_time_bounds(plan, arrival_time, return_dep_time)


async def itinerary_node(state: TravelState) -> dict[str, Any]:
    """Generate a personalised day-by-day suggested itinerary without inventing bookings."""
    req = state["request"]
    days = _trip_days(req["start_date"], req["end_date"])
    groq = GroqService()

    flights = state.get("flights") or []
    confirmed_flights = [f for f in flights if not _is_test_or_demo_flight(f)]

    if not groq.is_configured():
        return {
            "itinerary": _demo_itinerary(req, days, flights=confirmed_flights),
            "demo_flags": [True],
            "warnings": ["GROQ_API_KEY not configured; returning suggested demo itinerary."],
        }

    verified_hotels = [
        h.get("name")
        for h in (state.get("hotels") or [])
        if h.get("verification_status") in ("Source verified", "Booking availability verified")
    ]
    flight_summary = (
        ", ".join(
            f"{f.get('airline', 'Airline')} {f.get('flight_number') or ''} "
            f"({f.get('departure_airport')}->{f.get('arrival_airport')}, "
            f"dep {f.get('departure_time') or 'unconfirmed'}, "
            f"arr {f.get('arrival_time') or 'unconfirmed'})"
            for f in confirmed_flights[:2]
        )
        if confirmed_flights
        else "No confirmed live flight schedules available — leave arrival and departure timings unconfirmed and flexible."
    )
    hotel_summary = (
        ", ".join(verified_hotels[:3])
        if verified_hotels
        else "No verified hotel bookings — do not assume hotel amenities, sea-view rooms, or spa access."
    )

    system_prompt = (
        "You are a travel itinerary planner. Frame every activity clearly as a suggestion, never as a "
        "confirmed booking. NEVER invent restaurant prices, special menus, live music, guided tours, "
        "workshops, sea-view rooms, welcome refreshments, resort-provided meals, "
        "pre-booked private transfers, hotel spa facilities, or confirmed flight timings. "
        "Set estimated_cost to null unless an exact verified ticket price was provided. "
        "Preserve exact requested dates in sequence."
    )
    user_prompt = (
        f"Destination: {req['destination']}\n"
        f"Dates: {req['start_date']} to {req['end_date']} ({days} days)\n"
        f"Travelers: {req.get('travelers', 1)}\n"
        f"Budget: {req['budget']} {req.get('currency', 'USD')}\n"
        f"Interests: {req.get('interests', [])}\n"
        f"Notes: {req.get('notes', '')}\n"
        f"Flights: {flight_summary}\n"
        f"Verified Hotels: {hotel_summary}"
    )

    try:
        parsed = await groq.generate_structured(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=_ItineraryOutput,
            temperature=0.3,
            max_retries=2,
        )
        itinerary = [day.model_dump() for day in parsed.itinerary]
        if not itinerary:
            raise ValueError("Empty itinerary returned by Groq.")
        arr_ts = next((f.get("arrival_time") for f in confirmed_flights if f.get("arrival_time")), None)
        ret_dep_ts = next((f.get("return_departure_time") for f in confirmed_flights if f.get("return_departure_time")), None)
        itinerary = _enforce_flight_time_bounds(itinerary, arr_ts, ret_dep_ts)
        return {
            "itinerary": itinerary,
            "demo_flags": [False],
        }
    except Exception as exc:
        logger.warning("Itinerary agent failed (%s); using suggested fallback itinerary.", exc)
        return {
            "itinerary": _demo_itinerary(req, days, flights=confirmed_flights),
            "demo_flags": [True],
        }
