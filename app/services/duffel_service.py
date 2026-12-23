"""Duffel Flight Offers API v2 client with strict validation and offer revalidation."""

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.config import get_settings
from app.services.aviation_service import _extract_local_date, resolve_iata_codes

logger = logging.getLogger(__name__)


def _today() -> date:
    return date.today()


class DuffelFlightService:
    """Async adapter for Duffel Air Offer Requests v2."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        token = self.settings.duffel_api_token.strip()
        return bool(token) and not token.startswith("your_")

    def is_test_mode(self) -> bool:
        return self.settings.duffel_api_token.strip().startswith("duffel_test_")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.duffel_api_token.strip()}",
            "Duffel-Version": "v2",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def revalidate_offer(self, offer_id: str) -> dict[str, Any] | None:
        """Revalidate an individual Duffel offer via GET /air/offers/{id}."""
        if not self.is_configured() or not offer_id:
            return None
        base = self.settings.duffel_base_url.rstrip("/")
        url = f"{base}/air/offers/{offer_id}"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=self._headers())
                if resp.status_code != 200:
                    return None
                return (resp.json() or {}).get("data")
        except Exception as exc:
            logger.warning("Duffel offer revalidation failed for %s: %s", offer_id, exc)
            return None

    async def search_flights(
        self,
        origin: str,
        destination: str,
        departure_date: str,
        return_date: str | None = None,
        travelers: int = 1,
        cabin_class: str = "economy",
        trip_type: str = "round_trip",
        revalidate_top: bool = True,
        limit: int = 10,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        """Search dated flight offers using Duffel POST /air/offer_requests."""
        if not self.is_configured():
            return [], False, "DUFFEL_API_TOKEN is not configured."

        try:
            dep_d = date.fromisoformat(departure_date)
        except ValueError:
            return [], False, f"Invalid departure date '{departure_date}'."

        if dep_d < _today():
            return [], False, "Departure date is in the past; past dates are rejected."

        if trip_type == "round_trip" and return_date:
            try:
                ret_d = date.fromisoformat(return_date)
                if ret_d < dep_d:
                    return [], False, "Return date must be on or after departure date."
            except ValueError:
                return [], False, f"Invalid return date '{return_date}'."

        if travelers < 1 or travelers > 20:
            return [], False, "Passenger count must be between 1 and 20."

        origin_codes = resolve_iata_codes(origin)
        dest_codes = resolve_iata_codes(destination)
        if not origin_codes or not dest_codes or origin_codes == dest_codes:
            return [], False, f"Invalid origin/destination combination: '{origin}' -> '{destination}'."

        slices: list[dict[str, str]] = [
            {"origin": origin_codes[0], "destination": dest_codes[0], "departure_date": departure_date}
        ]
        if trip_type == "round_trip" and return_date:
            slices.append(
                {"origin": dest_codes[0], "destination": origin_codes[0], "departure_date": return_date}
            )

        payload = {
            "data": {
                "slices": slices,
                "passengers": [{"type": "adult"} for _ in range(travelers)],
                "cabin_class": cabin_class,
            }
        }

        base = self.settings.duffel_base_url.rstrip("/")
        url = f"{base}/air/offer_requests"
        retrieved_at = datetime.now(timezone.utc).isoformat()

        data: dict[str, Any] | None = None
        last_error: str | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(url, headers=self._headers(), json=payload)

                if resp.status_code in (401, 403):
                    return [], False, "Duffel authentication failed (check DUFFEL_API_TOKEN)."
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", 1.5 * (2**attempt)))
                    if attempt < 2:
                        await asyncio.sleep(min(retry_after, 5.0))
                        continue
                    return [], False, "Duffel rate limit reached. Please retry shortly."
                if resp.status_code >= 500:
                    last_error = f"Duffel server error (HTTP {resp.status_code})."
                    if attempt < 2:
                        await asyncio.sleep(1.0 * (attempt + 1))
                        continue
                    return [], False, last_error

                resp.raise_for_status()
                body = resp.json()
                if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
                    return [], False, "Malformed response received from Duffel."
                data = body["data"]
                break
            except httpx.TimeoutException:
                last_error = "Duffel flight search timed out."
                if attempt < 2:
                    await asyncio.sleep(1.0)
                    continue
                return [], False, last_error
            except ValueError:
                return [], False, "Malformed JSON returned by Duffel."
            except Exception as exc:
                logger.warning("Duffel request failed: %s", exc)
                return [], False, "Duffel flight provider is currently unavailable."

        raw_offers = (data or {}).get("offers") or []
        if not isinstance(raw_offers, list) or not raw_offers:
            return [], False, f"Duffel returned no matching flight offers for {origin_codes[0]} -> {dest_codes[0]} on {departure_date}."

        results: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_signatures: set[tuple[Any, ...]] = set()

        for offer in raw_offers:
            if not isinstance(offer, dict):
                continue
            offer_id = offer.get("id")
            if not offer_id or offer_id in seen_ids:
                continue

            try:
                price_val = float(offer.get("total_amount"))
            except (TypeError, ValueError):
                continue
            currency = (offer.get("total_currency") or "").strip().upper()
            if price_val <= 0 or len(currency) != 3:
                continue

            offer_slices = offer.get("slices") or []
            if not offer_slices or not isinstance(offer_slices[0], dict):
                continue
            segments = offer_slices[0].get("segments") or []
            if not segments or not isinstance(segments[0], dict):
                continue

            first_seg = segments[0]
            last_seg = segments[-1]
            seg_origin = ((first_seg.get("origin") or {}).get("iata_code") or "").upper()
            seg_dest = ((last_seg.get("destination") or {}).get("iata_code") or "").upper()
            if seg_origin not in origin_codes or seg_dest not in dest_codes:
                continue

            dep_at = first_seg.get("departing_at")
            arr_at = last_seg.get("arriving_at")
            if _extract_local_date(dep_at) != departure_date:
                continue

            return_dep_at = None
            if len(offer_slices) > 1 and isinstance(offer_slices[1], dict):
                ret_segs = offer_slices[1].get("segments") or []
                if ret_segs and isinstance(ret_segs[0], dict):
                    return_dep_at = ret_segs[0].get("departing_at")

            carrier = first_seg.get("operating_carrier") or first_seg.get("marketing_carrier") or {}
            airline_name = carrier.get("name") or "Unknown Airline"
            airline_code = carrier.get("iata_code")
            flight_num = first_seg.get("flight_number") or first_seg.get("operating_carrier_flight_number")
            sig = (airline_code, flight_num, seg_origin, seg_dest, dep_at, arr_at, price_val, currency)
            if sig in seen_signatures:
                continue

            seen_ids.add(offer_id)
            seen_signatures.add(sig)

            stops = max(0, len(segments) - 1)
            layovers = [
                (seg.get("destination") or {}).get("iata_code", "")
                for seg in segments[:-1]
                if (seg.get("destination") or {}).get("iata_code")
            ]

            baggage = None
            passengers_meta = first_seg.get("passengers") or []
            if passengers_meta and isinstance(passengers_meta[0], dict):
                bags = passengers_meta[0].get("baggages") or []
                if bags:
                    baggage = ", ".join(
                        f"{b.get('quantity', 1)}x {b.get('type', 'bag')}" for b in bags if isinstance(b, dict)
                    )

            is_test = self.is_test_mode()
            verification_status = "provider_verified"
            status_label = (
                "Duffel Test Offer — Not Real Flight Inventory"
                if is_test
                else "Live flight offer"
            )
            if revalidate_top and len(results) == 0:
                reval = await self.revalidate_offer(offer_id)
                if reval:
                    try:
                        reval_price = float(reval.get("total_amount", price_val))
                        if reval_price > 0:
                            price_val = reval_price
                            verification_status = "price_revalidated"
                            if not is_test:
                                status_label = "Revalidated flight offer"
                    except (TypeError, ValueError):
                        pass

            results.append(
                {
                    "airline": airline_name,
                    "airline_code": airline_code,
                    "flight_number": flight_num,
                    "departure_airport": seg_origin,
                    "arrival_airport": seg_dest,
                    "departure_time": dep_at,
                    "arrival_time": arr_at,
                    "return_departure_time": return_dep_at,
                    "duration": offer_slices[0].get("duration"),
                    "stops": stops,
                    "layovers": layovers,
                    "cabin_class": cabin_class,
                    "baggage_allowance": baggage,
                    "total_price": round(price_val, 2),
                    "currency": currency,
                    "status": "offer",
                    "provider": "duffel",
                    "offer_id": offer_id,
                    "retrieved_at": retrieved_at,
                    "data_origin": "test_data" if is_test else "live_api",
                    "verification_status": verification_status,
                    "status_label": status_label,
                    "is_estimate": is_test,
                    "note": (
                        "DUFFEL TEST MODE: Simulated test offer, not real flight inventory or bookable fare."
                        if is_test
                        else (
                            f"Duffel {trip_type.replace('_', '-')} offer for {travelers} adult(s) "
                            "(search-time offer, not a confirmed booking)."
                        )
                    ),
                }
            )
            if len(results) >= limit:
                break

        if not results:
            return [], False, "Duffel returned offers, but none passed route/date/price validation."
        test_warning = (
            "Duffel test token detected (duffel_test_*): returned offers are simulated test data, "
            "not real flight inventory."
            if self.is_test_mode()
            else None
        )
        return results, False, test_warning
