"""Amadeus Flight Offers & Hotel Offers API adapter."""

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


class AmadeusService:
    """Async adapter for Amadeus OAuth2, Flight Offers Search v2, and Hotel Offers Search v3."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        cid = self.settings.amadeus_client_id.strip()
        csec = self.settings.amadeus_client_secret.strip()
        return bool(cid and csec) and not cid.startswith("your_")

    async def _get_access_token(self, client: httpx.AsyncClient) -> tuple[str | None, str | None]:
        base = self.settings.amadeus_base_url.rstrip("/")
        url = f"{base}/v1/security/oauth2/token"
        data = {
            "grant_type": "client_credentials",
            "client_id": self.settings.amadeus_client_id.strip(),
            "client_secret": self.settings.amadeus_client_secret.strip(),
        }
        try:
            resp = await client.post(url, data=data)
            if resp.status_code in (401, 403):
                return None, "Amadeus authentication failed (check AMADEUS_CLIENT_ID/SECRET)."
            resp.raise_for_status()
            token = (resp.json() or {}).get("access_token")
            if not token:
                return None, "Amadeus token response missing access_token."
            return token, None
        except httpx.TimeoutException:
            return None, "Amadeus authentication timed out."
        except Exception as exc:
            logger.warning("Amadeus token error: %s", exc)
            return None, "Amadeus authentication service unavailable."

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
        limit: int = 10,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        """Search Amadeus Flight Offers Search v2 with strict route/date/price validation."""
        if not self.is_configured():
            return [], False, "Amadeus credentials are not configured."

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

        cabin_map = {
            "economy": "ECONOMY",
            "premium_economy": "PREMIUM_ECONOMY",
            "business": "BUSINESS",
            "first": "FIRST",
        }
        params: dict[str, Any] = {
            "originLocationCode": origin_codes[0],
            "destinationLocationCode": dest_codes[0],
            "departureDate": departure_date,
            "adults": travelers,
            "travelClass": cabin_map.get(cabin_class, "ECONOMY"),
            "max": limit,
        }
        if trip_type == "round_trip" and return_date:
            params["returnDate"] = return_date
        if currency:
            params["currencyCode"] = currency.upper()

        base = self.settings.amadeus_base_url.rstrip("/")
        url = f"{base}/v2/shopping/flight-offers"
        retrieved_at = datetime.now(timezone.utc).isoformat()

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                token, auth_err = await self._get_access_token(client)
                if not token:
                    return [], False, auth_err

                headers = {"Authorization": f"Bearer {token}"}
                resp: httpx.Response | None = None
                for attempt in range(3):
                    resp = await client.get(url, headers=headers, params=params)
                    if resp.status_code == 429 and attempt < 2:
                        await asyncio.sleep(min(float(resp.headers.get("Retry-After", 1.5 * (2**attempt))), 5.0))
                        continue
                    break

                assert resp is not None
                if resp.status_code in (401, 403):
                    return [], False, "Amadeus flight search authorization failed."
                if resp.status_code == 429:
                    return [], False, "Amadeus rate limit reached. Please retry shortly."
                resp.raise_for_status()
                body = resp.json()
        except httpx.TimeoutException:
            return [], False, "Amadeus flight search timed out."
        except ValueError:
            return [], False, "Malformed JSON returned by Amadeus flight search."
        except Exception as exc:
            logger.warning("Amadeus flight search failed: %s", exc)
            return [], False, "Amadeus flight service is currently unavailable."

        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            return [], False, "Malformed response received from Amadeus."

        carriers = ((body.get("dictionaries") or {}).get("carriers")) or {}
        raw_offers = body["data"]
        if not raw_offers:
            return [], False, f"Amadeus returned no matching flight offers for {origin_codes[0]} -> {dest_codes[0]}."

        results: list[dict[str, Any]] = []
        seen_sigs: set[tuple[Any, ...]] = set()

        for offer in raw_offers:
            if not isinstance(offer, dict):
                continue
            price_obj = offer.get("price") or {}
            try:
                total_price = float(price_obj.get("grandTotal") or price_obj.get("total"))
            except (TypeError, ValueError):
                continue
            curr = (price_obj.get("currency") or "").strip().upper()
            if total_price <= 0 or len(curr) != 3:
                continue

            itineraries = offer.get("itineraries") or []
            if not itineraries or not isinstance(itineraries[0], dict):
                continue
            segments = itineraries[0].get("segments") or []
            if not segments:
                continue

            first_seg = segments[0]
            last_seg = segments[-1]
            dep_info = first_seg.get("departure") or {}
            arr_info = last_seg.get("arrival") or {}
            seg_origin = (dep_info.get("iataCode") or "").upper()
            seg_dest = (arr_info.get("iataCode") or "").upper()
            if seg_origin not in origin_codes or seg_dest not in dest_codes:
                continue

            dep_at = dep_info.get("at")
            arr_at = arr_info.get("at")
            if _extract_local_date(dep_at) != departure_date:
                continue

            return_dep_at = None
            if len(itineraries) > 1 and isinstance(itineraries[1], dict):
                ret_segs = itineraries[1].get("segments") or []
                if ret_segs and isinstance(ret_segs[0], dict):
                    return_dep_at = (ret_segs[0].get("departure") or {}).get("at")

            carrier_code = first_seg.get("carrierCode")
            flight_num = f"{carrier_code}{first_seg.get('number')}" if carrier_code and first_seg.get("number") else first_seg.get("number")
            sig = (carrier_code, flight_num, seg_origin, seg_dest, dep_at, arr_at, total_price, curr)
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)

            results.append(
                {
                    "airline": carriers.get(carrier_code, carrier_code or "Unknown Airline"),
                    "airline_code": carrier_code,
                    "flight_number": flight_num,
                    "departure_airport": seg_origin,
                    "arrival_airport": seg_dest,
                    "departure_time": dep_at,
                    "arrival_time": arr_at,
                    "return_departure_time": return_dep_at,
                    "duration": itineraries[0].get("duration"),
                    "stops": max(0, len(segments) - 1),
                    "layovers": [
                        (seg.get("arrival") or {}).get("iataCode", "")
                        for seg in segments[:-1]
                        if (seg.get("arrival") or {}).get("iataCode")
                    ],
                    "cabin_class": cabin_class,
                    "baggage_allowance": None,
                    "total_price": round(total_price, 2),
                    "currency": curr,
                    "status": "offer",
                    "provider": "amadeus",
                    "offer_id": offer.get("id"),
                    "retrieved_at": retrieved_at,
                    "data_origin": "live_api",
                    "verification_status": "provider_verified",
                    "status_label": "Live flight offer",
                    "is_estimate": False,
                    "note": "Amadeus flight offer (search-time price, not a confirmed booking).",
                }
            )
            if len(results) >= limit:
                break

        if not results:
            return [], False, "Amadeus returned offers, but none passed route/date/price validation."
        return results, False, None

    async def search_hotels(
        self,
        destination: str,
        check_in: str,
        check_out: str,
        guests: int = 2,
        rooms: int = 1,
        currency: str | None = None,
        limit: int = 8,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        """Search Amadeus Hotel List v1 + Hotel Offers Search v3 for date-specific availability."""
        if not self.is_configured():
            return [], False, "Amadeus credentials are not configured."

        try:
            in_d = date.fromisoformat(check_in)
            out_d = date.fromisoformat(check_out)
            if out_d <= in_d:
                return [], False, "Check-out date must be after check-in date."
        except ValueError:
            return [], False, "Invalid check-in or check-out date."

        if guests < 1 or rooms < 1:
            return [], False, "Guests and rooms must be at least 1."

        city_codes = resolve_iata_codes(destination)
        if not city_codes:
            return [], False, f"Could not resolve IATA city code for '{destination}'."

        nights = (out_d - in_d).days
        base = self.settings.amadeus_base_url.rstrip("/")
        retrieved_at = datetime.now(timezone.utc).isoformat()

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                token, auth_err = await self._get_access_token(client)
                if not token:
                    return [], False, auth_err
                headers = {"Authorization": f"Bearer {token}"}

                list_resp = await client.get(
                    f"{base}/v1/reference-data/locations/hotels/by-city",
                    headers=headers,
                    params={"cityCode": city_codes[0]},
                )
                if list_resp.status_code in (401, 403):
                    return [], False, "Amadeus hotel list authorization failed."
                if list_resp.status_code == 429:
                    return [], False, "Amadeus hotel API rate limit reached."
                list_resp.raise_for_status()
                hotel_list = (list_resp.json() or {}).get("data") or []
                hotel_ids = [h.get("hotelId") for h in hotel_list[:15] if isinstance(h, dict) and h.get("hotelId")]
                if not hotel_ids:
                    return [], False, f"No Amadeus hotel IDs found for {city_codes[0]}."

                offers_params: dict[str, Any] = {
                    "hotelIds": ",".join(hotel_ids),
                    "checkInDate": check_in,
                    "checkOutDate": check_out,
                    "adults": guests,
                    "roomQuantity": rooms,
                }
                if currency:
                    offers_params["currency"] = currency.upper()

                offers_resp = await client.get(
                    f"{base}/v3/shopping/hotel-offers",
                    headers=headers,
                    params=offers_params,
                )
                if offers_resp.status_code == 429:
                    return [], False, "Amadeus hotel offers rate limit reached."
                offers_resp.raise_for_status()
                offers_body = offers_resp.json()
        except httpx.TimeoutException:
            return [], False, "Amadeus hotel search timed out."
        except ValueError:
            return [], False, "Malformed JSON returned by Amadeus hotel search."
        except Exception as exc:
            logger.warning("Amadeus hotel search failed: %s", exc)
            return [], False, "Amadeus hotel service is currently unavailable."

        raw_entries = (offers_body or {}).get("data") if isinstance(offers_body, dict) else None
        if not isinstance(raw_entries, list) or not raw_entries:
            return [], False, f"Amadeus returned no available hotel offers in {destination} for {check_in} to {check_out}."

        results: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for entry in raw_entries:
            if not isinstance(entry, dict) or not entry.get("available"):
                continue
            hotel_info = entry.get("hotel") or {}
            offers = entry.get("offers") or []
            if not offers or not isinstance(offers[0], dict):
                continue

            hotel_id = hotel_info.get("hotelId")
            name = (hotel_info.get("name") or "").strip()
            if not name or (hotel_id and hotel_id in seen_ids):
                continue

            first_offer = offers[0]
            price_obj = first_offer.get("price") or {}
            try:
                total_stay = float(price_obj.get("total"))
            except (TypeError, ValueError):
                continue
            curr = (price_obj.get("currency") or "").strip().upper()
            if total_stay <= 0 or len(curr) != 3:
                continue

            if hotel_id:
                seen_ids.add(hotel_id)

            room_desc = ((first_offer.get("room") or {}).get("description") or {}).get("text")
            room_type = ((first_offer.get("room") or {}).get("typeEstimated") or {}).get("category") or room_desc
            cancel_desc = None
            policies = first_offer.get("policies") or {}
            if policies.get("cancellations"):
                c0 = policies["cancellations"][0]
                cancel_desc = (c0.get("description") or {}).get("text") or c0.get("deadline")

            results.append(
                {
                    "name": name,
                    "hotel_id": hotel_id,
                    "location": hotel_info.get("cityCode") or city_codes[0],
                    "address": None,
                    "room_type": room_type,
                    "guests_supported": guests,
                    "available_rooms": rooms,
                    "star_rating": None,
                    "guest_rating": None,
                    "estimated_price_per_night": round(total_stay / max(1, nights), 2),
                    "total_stay_price": round(total_stay, 2),
                    "currency": curr,
                    "taxes_included": True if price_obj.get("taxes") else None,
                    "cancellation_policy": cancel_desc,
                    "meal_plan": first_offer.get("boardType"),
                    "provider": "amadeus",
                    "offer_id": first_offer.get("id"),
                    "source_name": "amadeus",
                    "source_url": None,
                    "summary": room_desc,
                    "data_origin": "live_api",
                    "verification_status": "Booking availability verified",
                    "retrieved_at": retrieved_at,
                    "price_verified": True,
                    "availability_verified": True,
                    "availability_note": f"Amadeus confirmed room offer for {check_in} to {check_out} ({guests} guest(s)).",
                    "is_estimate": False,
                }
            )
            if len(results) >= limit:
                break

        if not results:
            return [], False, f"No valid bookable hotel offers returned by Amadeus for {check_in} to {check_out}."
        return results, False, None
