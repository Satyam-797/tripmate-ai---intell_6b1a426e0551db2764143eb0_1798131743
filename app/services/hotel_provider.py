"""Unified hotel provider adapter routing between Amadeus Hotel Offers v3 and Tavily research."""

from typing import Any

from app.config import get_settings
from app.services.amadeus_service import AmadeusService


class HotelProviderService:
    """Routes hotel inventory searches to Amadeus when configured."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.amadeus = AmadeusService()

    async def search_inventory(
        self,
        destination: str,
        check_in: str,
        check_out: str,
        guests: int = 2,
        currency: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        mode = (self.settings.hotel_provider or "auto").strip().lower()
        if mode == "amadeus" or (mode == "auto" and self.amadeus.is_configured()):
            hotels, _, warning = await self.amadeus.search_hotels(
                destination=destination,
                check_in=check_in,
                check_out=check_out,
                guests=guests,
                currency=currency,
            )
            return hotels, warning
        return [], None
