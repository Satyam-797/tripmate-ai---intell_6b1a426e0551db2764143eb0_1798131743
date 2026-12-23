"""Unified flight provider adapter routing between Duffel, Amadeus, and AviationStack."""

from datetime import date
from typing import Any

from app.config import get_settings
from app.services.amadeus_service import AmadeusService
from app.services.aviation_service import AviationService
from app.services.duffel_service import DuffelFlightService


class FlightProviderService:
    """Routes flight queries to the best configured flight provider."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.duffel = DuffelFlightService()
        self.amadeus = AmadeusService()
        self.aviationstack = AviationService()

    async def search_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: str | None = None,
        travelers: int = 1,
        cabin_class: str = "economy",
        trip_type: str = "round_trip",
        currency: str | None = None,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        mode = (self.settings.flight_provider or "auto").strip().lower()

        if mode == "duffel" or (mode == "auto" and self.duffel.is_configured()):
            return await self.duffel.search_flights(
                origin=origin,
                destination=destination,
                departure_date=departure_date,
                return_date=return_date,
                travelers=travelers,
                cabin_class=cabin_class,
                trip_type=trip_type,
            )

        if mode == "amadeus" or (mode == "auto" and self.amadeus.is_configured()):
            return await self.amadeus.search_flights(
                origin=origin,
                destination=destination,
                departure_date=departure_date,
                return_date=return_date,
                travelers=travelers,
                cabin_class=cabin_class,
                trip_type=trip_type,
                currency=currency,
            )

        # Fallback to AviationStack only for schedule tracking (Free plan rejects future dates)
        flights, is_demo, warning = await self.aviationstack.search_flights(
            origin=origin,
            destination=destination,
            travel_date=departure_date,
        )
        # Ensure schedule-only AviationStack entries include explicit verification_status
        for f in flights:
            if f.get("data_origin") == "live_api":
                f.setdefault("provider", "aviationstack")
                f.setdefault("verification_status", "schedule_only")
            elif f.get("data_origin") == "demo_fallback":
                f.setdefault("provider", "demo")
                f.setdefault("verification_status", "unverified")

        if not flights and warning and "Future flight schedules are unavailable" in warning:
            try:
                if date.fromisoformat(departure_date) > date.today():
                    warning = (
                        f"{warning} Configure DUFFEL_API_TOKEN or AMADEUS_CLIENT_ID/SECRET "
                        "to enable dated future flight offers."
                    )
            except ValueError:
                pass
        return flights, is_demo, warning
