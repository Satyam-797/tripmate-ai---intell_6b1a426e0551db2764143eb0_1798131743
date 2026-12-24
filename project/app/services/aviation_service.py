"""AviationStack API client service with strict route and date validation."""

import logging
from datetime import date, datetime, timezone
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

AVIATIONSTACK_URL = "http://api.aviationstack.com/v1/flights"
FUTURE_PLAN_NOTICE = (
    "Future flight schedules are unavailable with the configured AviationStack Free plan. "
    "Upgrade your AviationStack subscription to access future schedules."
)

# Maintainable airport/location directory for autocomplete and IATA resolution.
AIRPORT_DIRECTORY: list[dict[str, str]] = [
    {"city": "Hyderabad", "airport": "Rajiv Gandhi International Airport", "iata": "HYD", "country": "India"},
    {"city": "Lucknow", "airport": "Chaudhary Charan Singh International Airport", "iata": "LKO", "country": "India"},
    {"city": "Bengaluru", "airport": "Kempegowda International Airport", "iata": "BLR", "country": "India"},
    {"city": "Delhi", "airport": "Indira Gandhi International Airport", "iata": "DEL", "country": "India"},
    {"city": "Mumbai", "airport": "Chhatrapati Shivaji Maharaj International Airport", "iata": "BOM", "country": "India"},
    {"city": "Chennai", "airport": "Chennai International Airport", "iata": "MAA", "country": "India"},
    {"city": "Kolkata", "airport": "Netaji Subhas Chandra Bose International Airport", "iata": "CCU", "country": "India"},
    {"city": "Goa", "airport": "Dabolim Airport", "iata": "GOI", "country": "India"},
    {"city": "Goa", "airport": "Manohar International Airport (Mopa)", "iata": "GOX", "country": "India"},
    {"city": "Hubballi", "airport": "Hubballi Airport", "iata": "HBX", "country": "India"},
    {"city": "Pune", "airport": "Pune Airport", "iata": "PNQ", "country": "India"},
    {"city": "Kochi", "airport": "Cochin International Airport", "iata": "COK", "country": "India"},
    {"city": "Jaipur", "airport": "Jaipur International Airport", "iata": "JAI", "country": "India"},
    {"city": "Ahmedabad", "airport": "Sardar Vallabhbhai Patel International Airport", "iata": "AMD", "country": "India"},
    {"city": "Varanasi", "airport": "Lal Bahadur Shastri International Airport", "iata": "VNS", "country": "India"},
    {"city": "Amritsar", "airport": "Sri Guru Ram Dass Jee International Airport", "iata": "ATQ", "country": "India"},
    {"city": "London", "airport": "Heathrow Airport", "iata": "LHR", "country": "United Kingdom"},
    {"city": "London", "airport": "Gatwick Airport", "iata": "LGW", "country": "United Kingdom"},
    {"city": "New York", "airport": "John F. Kennedy International Airport", "iata": "JFK", "country": "United States"},
    {"city": "New York", "airport": "Newark Liberty International Airport", "iata": "EWR", "country": "United States"},
    {"city": "Tokyo", "airport": "Haneda Airport", "iata": "HND", "country": "Japan"},
    {"city": "Tokyo", "airport": "Narita International Airport", "iata": "NRT", "country": "Japan"},
    {"city": "Paris", "airport": "Charles de Gaulle Airport", "iata": "CDG", "country": "France"},
    {"city": "Dubai", "airport": "Dubai International Airport", "iata": "DXB", "country": "UAE"},
    {"city": "Singapore", "airport": "Changi Airport", "iata": "SIN", "country": "Singapore"},
]

# City-to-IATA mapping. Note: Goa uses GOI (Dabolim) and GOX (Manohar Intl) — never GOA (Genoa, Italy).
CITY_TO_IATA: dict[str, list[str]] = {
    "hyderabad": ["HYD"],
    "hyd": ["HYD"],
    "lucknow": ["LKO"],
    "lko": ["LKO"],
    "bengaluru": ["BLR"],
    "bangalore": ["BLR"],
    "blr": ["BLR"],
    "goa": ["GOI", "GOX"],
    "goi": ["GOI"],
    "gox": ["GOX"],
    "hubballi": ["HBX"],
    "hubli": ["HBX"],
    "hbx": ["HBX"],
    "delhi": ["DEL"],
    "new delhi": ["DEL"],
    "mumbai": ["BOM"],
    "bombay": ["BOM"],
    "chennai": ["MAA"],
    "kolkata": ["CCU"],
    "pune": ["PNQ"],
    "kochi": ["COK"],
    "cochin": ["COK"],
    "jaipur": ["JAI"],
    "ahmedabad": ["AMD"],
    "varanasi": ["VNS"],
    "amritsar": ["ATQ"],
    "london": ["LHR", "LGW", "STN"],
    "new york": ["JFK", "EWR", "LGA"],
    "nyc": ["JFK", "EWR", "LGA"],
    "tokyo": ["HND", "NRT"],
    "paris": ["CDG", "ORY"],
    "dubai": ["DXB"],
    "singapore": ["SIN"],
}


def search_airports(query: str, limit: int = 8) -> list[dict[str, str]]:
    """Search airports case-insensitively by city, airport name, or IATA code."""
    q = query.strip().lower()
    if not q:
        return []
    matches = [
        item
        for item in AIRPORT_DIRECTORY
        if q in item["city"].lower()
        or q in item["airport"].lower()
        or q in item["iata"].lower()
    ]
    return matches[:limit]


def is_indian_domestic_route(origin: str, destination: str) -> bool:
    """Return True if both origin and destination resolve to Indian airports."""
    indian_cities = {item["city"].lower() for item in AIRPORT_DIRECTORY if item["country"] == "India"}
    indian_iatas = {item["iata"].upper() for item in AIRPORT_DIRECTORY if item["country"] == "India"}

    def _is_indian(loc: str) -> bool:
        cleaned = loc.strip()
        if cleaned.lower() in indian_cities or cleaned.upper() in indian_iatas:
            return True
        # Handle autocomplete display format like "Hyderabad (HYD)"
        if "(" in cleaned and cleaned.endswith(")"):
            inner = cleaned.rsplit("(", 1)[-1][:-1].strip().upper()
            city_part = cleaned.rsplit("(", 1)[0].strip().lower()
            if inner in indian_iatas or city_part in indian_cities:
                return True
        return False

    return _is_indian(origin) and _is_indian(destination)


def resolve_iata_codes(location: str) -> list[str]:
    """Resolve a city name or IATA code to valid airport IATA codes."""
    cleaned = location.strip().lower()
    if cleaned in CITY_TO_IATA:
        return CITY_TO_IATA[cleaned]
    if len(cleaned) == 3 and cleaned.isalpha():
        code = cleaned.upper()
        if code == "GOA":
            # Guard against GOA (Genoa, Italy) being confused with Goa, India
            return ["GOI", "GOX"]
        return [code]
    return []


def _extract_local_date(scheduled_ts: str | None) -> str | None:
    """Extract the local YYYY-MM-DD date from an ISO timestamp without UTC shifting."""
    if not scheduled_ts or not isinstance(scheduled_ts, str):
        return None
    ts = scheduled_ts.strip()
    if len(ts) >= 10 and ts[4] == "-" and ts[7] == "-":
        try:
            date.fromisoformat(ts[:10])
            return ts[:10]
        except ValueError:
            return None
    return None


def _parse_iso_datetime(scheduled_ts: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    if not scheduled_ts or not isinstance(scheduled_ts, str):
        return None
    ts = scheduled_ts.strip()
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _now_utc() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


class AviationService:
    """Async client for AviationStack flight data."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def is_configured(self) -> bool:
        key = self.settings.aviationstack_api_key.strip()
        return bool(key) and key != "your_aviationstack_api_key_here"

    async def search_flights(
        self,
        origin: str,
        destination: str,
        travel_date: str | None = None,
        limit: int = 10,
    ) -> tuple[list[dict[str, Any]], bool, str | None]:
        """Search flights using AviationStack Free-plan /flights endpoint only."""
        origin_codes = resolve_iata_codes(origin)
        dest_codes = resolve_iata_codes(destination)

        if not origin_codes or not dest_codes:
            return (
                [],
                False,
                f"No matching flight data available: could not resolve IATA airport codes for '{origin}' -> '{destination}'.",
            )

        # Future travel mode: Free plan does not support future schedules; never call /flightsFuture
        if travel_date:
            try:
                if date.fromisoformat(travel_date) > date.today():
                    return [], False, FUTURE_PLAN_NOTICE
            except ValueError:
                return [], False, f"Invalid travel date format: '{travel_date}'."

        if not self.is_configured():
            if self.settings.demo_mode:
                return (
                    self._demo_flights(origin_codes[0], dest_codes[0]),
                    True,
                    "AVIATIONSTACK_API_KEY not configured; returning DEMO DATA — NOT REAL FLIGHT INFORMATION.",
                )
            return [], True, "Flight information unavailable (AVIATIONSTACK_API_KEY not configured and demo mode is disabled)."

        matched_flights: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str | None, str | None, str | None, str | None, str | None]] = set()
        slot_groups: dict[tuple[str, str, str | None, str | None], dict[str, Any]] = {}
        saw_past_flights = False
        error_note: str | None = None
        now_utc = _now_utc()

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for dep_code in origin_codes:
                    for arr_code in dest_codes:
                        params: dict[str, Any] = {
                            "access_key": self.settings.aviationstack_api_key,
                            "dep_iata": dep_code,
                            "arr_iata": arr_code,
                            "limit": limit,
                        }

                        resp = await client.get(AVIATIONSTACK_URL, params=params)
                        payload = resp.json() if resp.content else {}

                        if "error" in payload:
                            error_note = self._classify_api_error(payload["error"], travel_date)
                            continue

                        resp.raise_for_status()
                        raw_flights = payload.get("data", []) or []
                        for item in raw_flights:
                            dep = item.get("departure") or {}
                            arr = item.get("arrival") or {}
                            ret_dep_iata = (dep.get("iata") or "").upper()
                            ret_arr_iata = (arr.get("iata") or "").upper()

                            if ret_dep_iata not in origin_codes or ret_arr_iata not in dest_codes:
                                continue

                            dep_scheduled = dep.get("scheduled")
                            arr_scheduled = arr.get("scheduled")
                            flight_date_ret = _extract_local_date(dep_scheduled)

                            if travel_date and (not flight_date_ret or flight_date_ret != travel_date):
                                continue

                            dep_dt = _parse_iso_datetime(dep_scheduled)
                            if dep_dt is None:
                                continue
                            if dep_dt <= now_utc:
                                saw_past_flights = True
                                continue

                            airline = (item.get("airline") or {}).get("name") or "Unknown Airline"
                            flight_info = item.get("flight") or {}
                            flight_num = flight_info.get("iata") or flight_info.get("number")

                            dedup_key = (
                                airline,
                                flight_num,
                                ret_dep_iata,
                                ret_arr_iata,
                                dep_scheduled,
                                arr_scheduled,
                            )
                            if dedup_key in seen_keys:
                                continue
                            seen_keys.add(dedup_key)

                            slot_key = (ret_dep_iata, ret_arr_iata, dep_scheduled, arr_scheduled)
                            code_label = f"{flight_num} ({airline})" if flight_num else airline
                            if slot_key in slot_groups:
                                existing = slot_groups[slot_key]
                                if code_label not in existing["_codeshares"]:
                                    existing["_codeshares"].append(code_label)
                                continue

                            entry = {
                                "airline": airline,
                                "flight_number": flight_num,
                                "departure_airport": ret_dep_iata,
                                "arrival_airport": ret_arr_iata,
                                "departure_time": dep_scheduled,
                                "arrival_time": arr_scheduled,
                                "status": item.get("flight_status"),
                                "data_origin": "live_api",
                                "status_label": "Current flight information",
                                "is_estimate": False,
                                "note": "Current flight information from AviationStack (ticket prices & seat availability not provided).",
                                "_codeshares": [],
                            }
                            slot_groups[slot_key] = entry
                            matched_flights.append(entry)

            for entry in matched_flights:
                codeshares = entry.pop("_codeshares", [])
                if codeshares:
                    entry["note"] += f" Associated codeshare/marketing flights: {', '.join(codeshares)} (operating carrier not assumed)."

            if not matched_flights:
                if saw_past_flights and not error_note:
                    return (
                        [],
                        False,
                        "No upcoming matching flights available (returned flights have already departed).",
                    )
                warning_msg = error_note or (
                    f"No matching current flight data available from AviationStack for "
                    f"{'/'.join(origin_codes)} -> {'/'.join(dest_codes)}"
                    f"{f' on {travel_date}' if travel_date else ''}."
                )
                return [], False, warning_msg

            return matched_flights[:limit], False, None
        except Exception as exc:
            logger.warning("AviationStack request failed: %s", exc)
            if self.settings.demo_mode:
                return (
                    self._demo_flights(origin_codes[0], dest_codes[0]),
                    True,
                    "Flight service unavailable; returning DEMO DATA — NOT REAL FLIGHT INFORMATION.",
                )
            return [], True, "Flight information unavailable (flight service network/API unavailable)."

    @staticmethod
    def _classify_api_error(err_info: dict[str, Any], travel_date: str | None) -> str:
        err_code = str(err_info.get("code", "")).lower()
        err_msg = str(err_info.get("message", "AviationStack API error"))
        logger.warning("AviationStack API error (%s): %s", err_code, err_msg)

        if "invalid_access_key" in err_code or "access_key" in err_msg.lower():
            return "Invalid AviationStack API key configured."
        if "rate_limit" in err_code or "usage_limit" in err_code or "429" in err_msg:
            return "AviationStack API rate limit reached. Please try again later."
        if "restrict" in err_code or "subscription" in err_msg.lower() or "function" in err_code:
            return (
                f"Configured AviationStack plan does not provide future-flight data "
                f"for {travel_date or 'the requested date'}."
            )
        return f"AviationStack API error: {err_msg}"

    @staticmethod
    def _demo_flights(origin: str, destination: str) -> list[dict[str, Any]]:
        return [
            {
                "airline": "Demo Air",
                "flight_number": "DA101",
                "departure_airport": origin,
                "arrival_airport": destination,
                "departure_time": "09:00 (demo)",
                "arrival_time": "12:30 (demo)",
                "status": "demo",
                "data_origin": "demo_fallback",
                "status_label": "DEMO DATA — NOT REAL FLIGHT INFORMATION",
                "is_estimate": True,
                "note": "DEMO DATA — NOT REAL FLIGHT INFORMATION.",
            }
        ]
