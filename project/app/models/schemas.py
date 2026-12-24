"""Pydantic schemas for travel planning requests and responses."""

from datetime import date
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class TravelRequest(BaseModel):
    """Incoming natural-language or structured travel planning request."""

    origin: str = Field(..., min_length=2, max_length=100, description="Departure city or airport code")
    origin_iata: str | None = Field(default=None, min_length=3, max_length=3, description="Optional selected origin IATA code")
    destination: str = Field(..., min_length=2, max_length=100, description="Destination city or airport code")
    destination_iata: str | None = Field(default=None, min_length=3, max_length=3, description="Optional selected destination IATA code")
    start_date: date = Field(..., description="Trip start date (YYYY-MM-DD)")
    end_date: date = Field(..., description="Trip end date (YYYY-MM-DD)")
    budget: float = Field(..., gt=0, description="Total trip budget")
    currency: str | None = Field(default=None, min_length=3, max_length=3, description="ISO currency code")
    travelers: int = Field(default=1, ge=1, le=20, description="Number of travelers")
    cabin_class: Literal["economy", "premium_economy", "business", "first"] = Field(
        default="economy",
        description="Cabin class for flight search",
    )
    trip_type: Literal["one_way", "round_trip"] = Field(
        default="round_trip",
        description="Journey type",
    )
    interests: list[str] = Field(default_factory=list, description="Traveler interests, e.g. food, history, nature")
    notes: str | None = Field(default=None, max_length=1000, description="Additional preferences")
    thread_id: str | None = Field(default=None, description="Optional thread ID to resume an existing session")

    @model_validator(mode="after")
    def validate_dates_and_currency(self) -> "TravelRequest":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if self.currency:
            self.currency = self.currency.upper()
        else:
            from app.services.aviation_service import is_indian_domestic_route

            origin_val = self.origin_iata or self.origin
            dest_val = self.destination_iata or self.destination
            self.currency = "INR" if is_indian_domestic_route(origin_val, dest_val) else "USD"
        return self


class FlightOption(BaseModel):
    """Flight option returned by the Flight Research Agent."""

    airline: str
    airline_code: str | None = None
    flight_number: str | None = None
    departure_airport: str | None = None
    arrival_airport: str | None = None
    departure_time: str | None = None
    arrival_time: str | None = None
    return_departure_time: str | None = None
    duration: str | None = None
    stops: int | None = None
    layovers: list[str] = Field(default_factory=list)
    cabin_class: str | None = None
    baggage_allowance: str | None = None
    total_price: float | None = None
    currency: str | None = None
    status: str | None = None
    provider: str | None = None
    offer_id: str | None = None
    retrieved_at: str | None = None
    data_origin: Literal["live_api", "test_data", "demo_fallback", "web_research", "unavailable"] = "demo_fallback"
    verification_status: Literal[
        "provider_verified",
        "price_revalidated",
        "schedule_only",
        "unverified",
        "unavailable",
    ] = "unverified"
    status_label: str = "Demo data"
    is_estimate: bool = True
    note: str | None = None


class HotelOption(BaseModel):
    """Hotel option returned by the Hotel Research Agent."""

    name: str
    hotel_id: str | None = None
    location: str | None = None
    address: str | None = None
    room_type: str | None = None
    guests_supported: int | None = None
    available_rooms: int | None = None
    star_rating: str | None = None
    guest_rating: str | None = None
    estimated_price_per_night: float | None = None
    total_stay_price: float | None = None
    currency: str | None = None
    taxes_included: bool | None = None
    cancellation_policy: str | None = None
    meal_plan: str | None = None
    provider: str | None = None
    offer_id: str | None = None
    source_name: str | None = None
    source_url: str | None = None
    summary: str | None = None
    data_origin: Literal["live_api", "demo_fallback", "web_research", "unavailable"] = "web_research"
    verification_status: Literal[
        "Source verified",
        "Unverified search result",
        "Booking availability verified",
    ] = "Unverified search result"
    retrieved_at: str | None = None
    price_verified: bool = False
    availability_verified: bool = False
    availability_note: str = "General hotel research — availability for requested dates not verified."
    is_estimate: bool = True


class ItineraryActivity(BaseModel):
    """Single activity within a day's itinerary."""

    time: str
    title: str
    description: str
    estimated_cost: float | None = None


class DayItinerary(BaseModel):
    """Day-by-day itinerary plan."""

    day: int
    date: str | None = None
    theme: str
    activities: list[ItineraryActivity] = Field(default_factory=list)


class BudgetBreakdown(BaseModel):
    """Budget summary separating user target budget from sourced/estimated costs."""

    user_budget: float = 0.0
    accommodation: float | None = None
    transport: float | None = None
    food: float | None = None
    activities: float | None = None
    total_estimated: float | None = None
    currency: str = "USD"
    within_budget: bool | None = None
    is_estimate: bool = True
    note: str | None = None


class ExternalSearchLinks(BaseModel):
    """External live search links for user convenience (not API-verified results)."""

    flights_search_url: str | None = None
    flights_search_label: str = "Search Live Flights (External — Google Flights)"
    hotels_search_url: str | None = None
    hotels_search_label: str = "Search Hotels & Check Availability (External)"
    disclaimer: str = "External live search links only — not API-verified availability, prices, or confirmed bookings."


class TravelPlanResponse(BaseModel):
    """Final structured travel plan response."""

    thread_id: str
    mode: str = Field(description="live, partial_demo, or demo")
    origin: str = ""
    destination: str
    start_date: str | None = None
    end_date: str | None = None
    travelers: int = 1
    summary: str
    flights: list[FlightOption] = Field(default_factory=list)
    hotels: list[HotelOption] = Field(default_factory=list)
    itinerary: list[DayItinerary] = Field(default_factory=list)
    budget_breakdown: BudgetBreakdown
    external_links: ExternalSearchLinks | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
