"""Basic tests for input validation and FastAPI endpoints."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "app" in data


def test_home_page() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "TripMate AI" in response.text


def test_plan_validation_error_on_invalid_dates() -> None:
    payload = {
        "origin": "NYC",
        "destination": "Paris",
        "start_date": "2026-06-10",
        "end_date": "2026-06-05",
        "budget": 2000,
    }
    response = client.post("/api/plan", json=payload)
    assert response.status_code == 422


def test_create_and_retrieve_plan_demo_mode() -> None:
    payload = {
        "origin": "NYC",
        "destination": "Tokyo",
        "start_date": "2026-07-01",
        "end_date": "2026-07-03",
        "budget": 3000,
        "currency": "USD",
        "travelers": 2,
        "interests": ["food", "culture"],
    }
    create_resp = client.post("/api/plan", json=payload)
    assert create_resp.status_code == 200
    data = create_resp.json()
    assert data["destination"] == "Tokyo"
    assert data["thread_id"]
    assert len(data["itinerary"]) == 3

    get_resp = client.get(f"/api/plan/{data['thread_id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["thread_id"] == data["thread_id"]


def test_get_nonexistent_plan_returns_404() -> None:
    response = client.get("/api/plan/nonexistent-thread-id")
    assert response.status_code == 404


def test_bengaluru_to_goa_plan_and_hotel_structure() -> None:
    payload = {
        "origin": "BLR",
        "destination": "Goa",
        "start_date": "2026-12-26",
        "end_date": "2026-12-29",
        "budget": 40000,
        "currency": "INR",
        "travelers": 2,
        "interests": ["beach", "food"],
    }
    response = client.post("/api/plan", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["destination"] == "Goa"
    assert data["budget_breakdown"]["currency"] == "INR"
    assert len(data["hotels"]) > 0
    for hotel in data["hotels"]:
        assert "name" in hotel and hotel["name"]
        assert "2026-12-26" in hotel["availability_note"]
        assert "2026-12-29" in hotel["availability_note"]
        assert hotel["verification_status"] == "Unverified search result"
        assert hotel["price_verified"] is False
        assert hotel["availability_verified"] is False
        assert "Estimate" not in hotel["name"]
    assert data["flights"] == [] or all(
        f["departure_airport"] == "BLR" and f["arrival_airport"] in ("GOI", "GOX")
        for f in data["flights"]
    )


def test_hotel_normalization_dedup_and_url_validation() -> None:
    from app.agents.hotel_agent import _normalize_hotels, is_generic_travel_article, is_valid_http_url
    from app.models.schemas import HotelOption

    assert is_valid_http_url("https://www.booking.com/hotel/in/example.html") is True
    assert is_valid_http_url("javascript:alert(1)") is False
    assert is_valid_http_url("not-a-url") is False
    assert is_generic_travel_article("10 Best Hotels in Goa", "https://example.com/best-hotels-goa") is True

    raw = [
        HotelOption(
            name="Taj Fort Aguada",
            location=None,
            estimated_price_per_night=150.0,
            currency="EUR",
            star_rating=None,
            source_url="https://www.example.com/hotel/taj-fort-aguada",
        ),
        HotelOption(
            name="Taj Fort Aguada",  # duplicate
            source_url="https://www.example.com/hotel/taj-fort-aguada",
        ),
        HotelOption(
            name="Alila Diwa Goa",
            source_url="https://www.example.com/hotel/taj-fort-aguada",  # shared URL
        ),
        HotelOption(
            name="10 Best Hotels in Goa 2027",
            star_rating="5-star",
            estimated_price_per_night=9999.0,
            currency="INR",
            source_url="https://travelblog.example.com/best-hotels",
        ),
    ]
    normalized = _normalize_hotels(
        raw, "2027-01-15", "2027-01-19", "2026-12-22T00:00:00Z", is_demo=False, source_checked=True
    )
    # Generic article "10 Best Hotels in Goa 2027" is rejected completely
    assert len(normalized) == 2
    assert normalized[0]["location"] is None
    assert normalized[0]["estimated_price_per_night"] == 150.0
    assert normalized[0]["currency"] == "EUR"
    assert normalized[0]["source_url"] == "https://www.example.com/hotel/taj-fort-aguada"
    assert normalized[0]["source_name"] == "example.com"
    assert normalized[1]["source_url"] is None  # shared URL stripped


def test_groq_429_detection_and_retry_after() -> None:
    from app.services.groq_service import GroqService

    err = RuntimeError("Error code: 429 - Rate limit reached for model on tokens per minute. Please try again in 4.5s.")
    assert GroqService._is_rate_limit_error(err) is True
    assert GroqService._extract_retry_after(err) == 4.5


def test_hotel_source_verified_vs_unverified() -> None:
    from app.agents.hotel_agent import _normalize_hotels
    from app.models.schemas import HotelOption

    raw = [
        HotelOption(
            name="Taj Holiday Village",
            location="Goa",
            source_url="https://www.tajhotels.com/en-in/taj/taj-holiday-village-goa/",
            summary="Beachfront resort in Candolim, Goa.",
        )
    ]
    verified = _normalize_hotels(
        raw, "2026-12-26", "2026-12-29", "2026-12-22T00:00:00Z", is_demo=False, source_checked=True
    )
    assert verified[0]["verification_status"] == "Source verified"
    assert verified[0]["availability_verified"] is False

    demo_unverified = _normalize_hotels(
        raw, "2026-12-26", "2026-12-29", "2026-12-22T00:00:00Z", is_demo=True, source_checked=True
    )
    assert demo_unverified[0]["verification_status"] == "Unverified search result"


def test_windows_event_loop_policy() -> None:
    import asyncio
    import sys

    if sys.platform == "win32":
        assert isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsSelectorEventLoopPolicy)


def test_iata_mapping_blr_to_goi_gox_never_goa() -> None:
    from app.services.aviation_service import resolve_iata_codes

    assert resolve_iata_codes("Bengaluru") == ["BLR"]
    assert resolve_iata_codes("Goa") == ["GOI", "GOX"]
    assert resolve_iata_codes("GOA") == ["GOI", "GOX"]
    assert "GOA" not in resolve_iata_codes("Goa")


def test_flight_validation_rejects_fco_goa_and_wrong_dates(monkeypatch) -> None:
    import asyncio
    from unittest.mock import AsyncMock
    from app.services.aviation_service import FUTURE_PLAN_NOTICE, AviationService

    service = AviationService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.aviationstack_api_key = "test_key"

    mock_client = AsyncMock()
    monkeypatch.setattr("app.services.aviation_service.httpx.AsyncClient", lambda timeout: mock_client)

    flights, is_demo, warning = asyncio.run(
        service.search_flights("Bengaluru", "Goa", travel_date="2027-01-15")
    )
    mock_client.__aenter__.assert_not_called()
    assert flights == []
    assert is_demo is False
    assert warning == FUTURE_PLAN_NOTICE


def test_deterministic_budget_preserves_inr_and_separates_unavailable_costs() -> None:
    from app.agents.final_agent import _calculate_budget

    state = {
        "request": {
            "origin": "Bengaluru",
            "destination": "Goa",
            "start_date": "2027-01-15",
            "end_date": "2027-01-19",
            "budget": 30000,
            "currency": "INR",
            "travelers": 2,
        },
        "flights": [],
        "hotels": [{"name": "Sample Hotel", "estimated_price_per_night": None, "currency": None}],
        "itinerary": [],
    }
    budget = _calculate_budget(state)
    assert budget["currency"] == "INR"
    assert budget["user_budget"] == 30000.0
    assert budget["accommodation"] is None
    assert budget["transport"] is None
    assert budget["total_estimated"] is None
    assert budget["within_budget"] is None


def test_demo_itinerary_no_invented_bookings_or_amenities() -> None:
    from app.agents.itinerary_agent import _demo_itinerary

    plan = _demo_itinerary(
        {"destination": "Goa", "start_date": "2027-01-15", "end_date": "2027-01-17", "interests": ["beach"]},
        3,
    )
    assert len(plan) == 3
    assert [d["date"] for d in plan] == ["2027-01-15", "2027-01-16", "2027-01-17"]
    text = str(plan).lower()
    forbidden_phrases = (
        "sea-view",
        "welcome refreshment",
        "pre-booked",
        "spa facility",
        "confirmed booking",
        "confirmed reservation",
        "complimentary",
        "included meal",
    )
    for forbidden in forbidden_phrases:
        assert forbidden not in text
    assert "unconfirmed" in text


def test_airport_autocomplete_case_insensitive_and_multi_airport() -> None:
    # Lowercase, uppercase, mixed-case, and whitespace
    resp_h = client.get("/api/airports?q=h")
    assert resp_h.status_code == 200
    cities_h = {item["city"] for item in resp_h.json()["results"]}
    assert "Hyderabad" in cities_h
    assert "Hubballi" in cities_h

    resp_hy = client.get("/api/airports?q=%20HY%20")
    assert resp_hy.status_code == 200
    assert any(item["iata"] == "HYD" for item in resp_hy.json()["results"])

    resp_luck = client.get("/api/airports?q=LuCk")
    assert resp_luck.status_code == 200
    assert any(item["iata"] == "LKO" for item in resp_luck.json()["results"])

    # Multiple airports for Goa
    resp_goa = client.get("/api/airports?q=goa")
    assert resp_goa.status_code == 200
    goa_iatas = {item["iata"] for item in resp_goa.json()["results"]}
    assert goa_iatas == {"GOI", "GOX"}

    # Unsupported location returns empty list
    resp_unknown = client.get("/api/airports?q=AtlantisNowhere")
    assert resp_unknown.status_code == 200
    assert resp_unknown.json()["results"] == []


def test_hyderabad_to_lucknow_iata_resolution() -> None:
    from app.services.aviation_service import resolve_iata_codes

    assert resolve_iata_codes("Hyderabad") == ["HYD"]
    assert resolve_iata_codes("  hyderabad ") == ["HYD"]
    assert resolve_iata_codes("Lucknow") == ["LKO"]
    assert resolve_iata_codes("LKO") == ["LKO"]


def test_aviationstack_future_endpoint_and_route_matching(monkeypatch) -> None:
    import asyncio
    from unittest.mock import AsyncMock
    from app.services.aviation_service import FUTURE_PLAN_NOTICE, AviationService

    service = AviationService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.aviationstack_api_key = "test_key"

    mock_client = AsyncMock()
    monkeypatch.setattr("app.services.aviation_service.httpx.AsyncClient", lambda timeout: mock_client)

    flights, is_demo, warning = asyncio.run(
        service.search_flights("Hyderabad", "Lucknow", travel_date="2027-01-15")
    )
    # Free-plan architecture: never calls /flightsFuture or any paid endpoint
    mock_client.__aenter__.assert_not_called()
    assert flights == []
    assert is_demo is False
    assert warning == FUTURE_PLAN_NOTICE


def test_aviationstack_current_flights_and_demo_modes(monkeypatch) -> None:
    import asyncio
    from datetime import date, datetime, timezone
    from unittest.mock import AsyncMock, MagicMock
    from app.services.aviation_service import AVIATIONSTACK_URL, AviationService

    today_str = date.today().isoformat()
    monkeypatch.setattr(
        "app.services.aviation_service._now_utc",
        lambda: datetime.fromisoformat(f"{today_str}T00:00:00+00:00"),
    )
    service = AviationService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.aviationstack_api_key = "test_key"

    captured_urls: list[str] = []
    mock_response = MagicMock()
    mock_response.content = b"{}"
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "data": [
            {
                "airline": {"name": "IndiGo"},
                "flight": {"iata": "6E512"},
                "departure": {"iata": "HYD", "scheduled": f"{today_str}T08:15:00+05:30"},
                "arrival": {"iata": "LKO", "scheduled": f"{today_str}T10:20:00+05:30"},
            },
            {
                "airline": {"name": "WrongRoute"},
                "flight": {"iata": "WR999"},
                "departure": {"iata": "DEL", "scheduled": f"{today_str}T09:00:00+05:30"},
                "arrival": {"iata": "BOM", "scheduled": f"{today_str}T11:00:00+05:30"},
            },
        ]
    }

    async def fake_get(url, params=None):
        captured_urls.append(url)
        return mock_response

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get = fake_get
    monkeypatch.setattr("app.services.aviation_service.httpx.AsyncClient", lambda timeout: mock_client)

    flights, is_demo, warning = asyncio.run(
        service.search_flights("Hyderabad", "Lucknow", travel_date=today_str)
    )
    assert captured_urls == [AVIATIONSTACK_URL]
    assert len(flights) == 1
    assert flights[0]["status_label"] == "Current flight information"
    assert is_demo is False
    assert warning is None

    # Demo mode enabled vs disabled when unconfigured
    monkeypatch.setattr(service, "is_configured", lambda: False)
    service.settings.demo_mode = True
    demo_flights, is_demo_on, _ = asyncio.run(service.search_flights("Hyderabad", "Lucknow"))
    assert is_demo_on is True
    assert demo_flights[0]["status_label"] == "DEMO DATA — NOT REAL FLIGHT INFORMATION"

    service.settings.demo_mode = False
    no_flights, is_demo_off, off_warning = asyncio.run(service.search_flights("Hyderabad", "Lucknow"))
    assert is_demo_off is True
    assert no_flights == []
    assert "demo mode is disabled" in (off_warning or "").lower()


def test_flight_date_validation_timezone_and_missing_timestamp(monkeypatch) -> None:
    import asyncio
    from datetime import date as real_date, datetime, timezone
    from unittest.mock import AsyncMock, MagicMock
    from app.services.aviation_service import AVIATIONSTACK_URL, AviationService

    class FakeDate(real_date):
        @classmethod
        def today(cls):
            return real_date(2027, 1, 15)

    monkeypatch.setattr("app.services.aviation_service.date", FakeDate)
    monkeypatch.setattr(
        "app.services.aviation_service._now_utc",
        lambda: datetime(2027, 1, 15, 10, 0, 0, tzinfo=timezone.utc),
    )

    service = AviationService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.aviationstack_api_key = "test_key"

    captured_urls: list[str] = []
    mock_response = MagicMock()
    mock_response.content = b"{}"
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "data": [
            # Valid route, valid local date (2027-01-15T23:50:00+05:30 -> local date 2027-01-15)
            {
                "airline": {"name": "IndiGo"},
                "flight": {"iata": "6E101"},
                "departure": {"iata": "BLR", "scheduled": "2027-01-15T23:50:00+05:30"},
                "arrival": {"iata": "GOI", "scheduled": "2027-01-16T01:05:00+05:30"},
            },
            # Missing scheduled departure timestamp -> rejected
            {
                "airline": {"name": "MissingTimeAir"},
                "flight": {"iata": "MT202"},
                "departure": {"iata": "BLR"},
                "arrival": {"iata": "GOI", "scheduled": "2027-01-15T12:00:00+05:30"},
            },
            # Wrong route (DEL -> GOI) -> rejected
            {
                "airline": {"name": "WrongRouteAir"},
                "flight": {"iata": "WR303"},
                "departure": {"iata": "DEL", "scheduled": "2027-01-15T10:00:00+05:30"},
                "arrival": {"iata": "GOI", "scheduled": "2027-01-15T12:30:00+05:30"},
            },
        ]
    }

    async def fake_get(url, params=None):
        captured_urls.append(url)
        return mock_response

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get = fake_get
    monkeypatch.setattr("app.services.aviation_service.httpx.AsyncClient", lambda timeout: mock_client)

    flights, _, _ = asyncio.run(
        service.search_flights("Bengaluru", "Goa", travel_date="2027-01-15")
    )
    assert all(url == AVIATIONSTACK_URL for url in captured_urls)
    assert len(flights) == 1
    assert flights[0]["flight_number"] == "6E101"


def test_past_flights_filtered_and_codeshares_identified(monkeypatch) -> None:
    import asyncio
    from datetime import date as real_date, datetime, timezone
    from unittest.mock import AsyncMock, MagicMock
    from app.services.aviation_service import AviationService

    class FakeDate(real_date):
        @classmethod
        def today(cls):
            return real_date(2026, 12, 23)

    monkeypatch.setattr("app.services.aviation_service.date", FakeDate)
    # 13:30 UTC == 19:00 IST (+05:30)
    monkeypatch.setattr(
        "app.services.aviation_service._now_utc",
        lambda: datetime(2026, 12, 23, 13, 30, 0, tzinfo=timezone.utc),
    )

    service = AviationService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.aviationstack_api_key = "test_key"

    mock_response = MagicMock()
    mock_response.content = b"{}"
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "data": [
            # Already departed (18:00+05:30 == 12:30 UTC < 13:30 UTC)
            {
                "airline": {"name": "IndiGo"},
                "flight": {"iata": "6E100"},
                "departure": {"iata": "HYD", "scheduled": "2026-12-23T18:00:00+05:30"},
                "arrival": {"iata": "LKO", "scheduled": "2026-12-23T20:00:00+05:30"},
            },
            # Upcoming (20:00+05:30 == 14:30 UTC > 13:30 UTC)
            {
                "airline": {"name": "IndiGo"},
                "flight": {"iata": "6E200"},
                "departure": {"iata": "HYD", "scheduled": "2026-12-23T20:00:00+05:30"},
                "arrival": {"iata": "LKO", "scheduled": "2026-12-23T22:15:00+05:30"},
            },
            # Exact duplicate of 6E200 -> removed
            {
                "airline": {"name": "IndiGo"},
                "flight": {"iata": "6E200"},
                "departure": {"iata": "HYD", "scheduled": "2026-12-23T20:00:00+05:30"},
                "arrival": {"iata": "LKO", "scheduled": "2026-12-23T22:15:00+05:30"},
            },
            # Possible codeshare (same slot, different airline/flight) -> kept and labelled
            {
                "airline": {"name": "Air India"},
                "flight": {"iata": "AI900"},
                "departure": {"iata": "HYD", "scheduled": "2026-12-23T20:00:00+05:30"},
                "arrival": {"iata": "LKO", "scheduled": "2026-12-23T22:15:00+05:30"},
            },
        ]
    }

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = mock_response
    monkeypatch.setattr("app.services.aviation_service.httpx.AsyncClient", lambda timeout: mock_client)

    flights, _, warning = asyncio.run(
        service.search_flights("Hyderabad", "Lucknow", travel_date="2026-12-23")
    )
    assert warning is None
    assert len(flights) == 1
    assert flights[0]["flight_number"] == "6E200"
    assert "AI900 (Air India)" in flights[0]["note"]
    assert "operating carrier not assumed" in flights[0]["note"]


def test_estimated_hotel_prices_excluded_from_sourced_budget_and_varied_itinerary() -> None:
    from app.agents.final_agent import _calculate_budget
    from app.agents.hotel_agent import is_generic_travel_article
    from app.agents.itinerary_agent import _demo_itinerary

    assert is_generic_travel_article("The Leela Mumbai", "https://www.tripadvisor.in/Hotels-g304554-Mumbai.html") is True
    assert is_generic_travel_article("Hotel", "https://www.traveloka.com/en-en/hotel/india") is True
    assert is_generic_travel_article("Hotel", "https://www.skyscanner.co.in/hotels") is True

    state = {
        "request": {
            "origin": "HYD",
            "destination": "BOM",
            "start_date": "2026-12-23",
            "end_date": "2027-01-02",
            "budget": 20000,
            "currency": "USD",
            "travelers": 2,
        },
        "flights": [],
        "hotels": [
            {
                "name": "The Leela Mumbai",
                "estimated_price_per_night": 17.0,
                "currency": "USD",
                "price_verified": False,
            }
        ],
        "itinerary": [],
    }
    budget = _calculate_budget(state)
    assert budget["user_budget"] == 20000.0
    assert budget["currency"] == "USD"
    assert budget["accommodation"] is None
    assert budget["total_estimated"] is None

    plan = _demo_itinerary(state["request"], 4, flights=[])
    assert plan[0]["activities"][0]["time"] == "Flexible"
    themes = [d["theme"] for d in plan]
    assert len(set(themes)) == len(themes)


def test_sqlalchemy_model_and_render_url_normalization() -> None:
    from app.database.connection import normalize_sqlalchemy_url
    from app.database.models import Base, TripSession

    assert "trip_sessions" in Base.metadata.tables
    assert TripSession.__tablename__ == "trip_sessions"
    assert (
        normalize_sqlalchemy_url("postgres://user:pass@host:5432/db")
        == "postgresql+psycopg://user:pass@host:5432/db"
    )
    assert (
        normalize_sqlalchemy_url("postgresql://user:pass@localhost:5432/tripmate_ai")
        == "postgresql+psycopg://user:pass@localhost:5432/tripmate_ai"
    )


def test_indian_domestic_currency_default_and_explicit_override() -> None:
    from datetime import date
    from app.models.schemas import TravelRequest

    domestic = TravelRequest(
        origin="Hyderabad",
        destination="Mumbai",
        start_date=date(2027, 1, 15),
        end_date=date(2027, 1, 18),
        budget=25000,
    )
    assert domestic.currency == "INR"

    explicit = TravelRequest(
        origin="Hyderabad",
        destination="Mumbai",
        start_date=date(2027, 1, 15),
        end_date=date(2027, 1, 18),
        budget=500,
        currency="USD",
    )
    assert explicit.currency == "USD"

    explicit_eur = TravelRequest(
        origin="Mumbai",
        destination="Lucknow",
        start_date=date(2027, 1, 15),
        end_date=date(2027, 1, 18),
        budget=400,
        currency="EUR",
    )
    assert explicit_eur.currency == "EUR"


def test_api_plan_hyd_to_bom_auto_currency_returns_inr() -> None:
    payload = {
        "origin": "Hyderabad (HYD)",
        "origin_iata": "HYD",
        "destination": "Mumbai (BOM)",
        "destination_iata": "BOM",
        "start_date": "2027-01-15",
        "end_date": "2027-01-18",
        "budget": 14000,
        "currency": None,
        "travelers": 2,
    }
    response = client.post("/api/plan", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["budget_breakdown"]["currency"] == "INR"
    assert data["budget_breakdown"]["user_budget"] == 14000.0


def test_itinerary_clean_city_name_and_no_generic_placeholders() -> None:
    from app.agents.itinerary_agent import _demo_itinerary

    plan = _demo_itinerary(
        {"destination": "Mumbai (BOM)", "start_date": "2027-01-15", "end_date": "2027-01-17", "interests": ["food"]},
        3,
        flights=[],
    )
    assert "(BOM)" not in str(plan)
    assert plan[0]["activities"][0]["time"] == "Flexible"
    assert plan[-1]["activities"][-1]["time"] == "Flexible"
    assert "Local Dining in Mumbai" not in str(plan)


def test_duffel_flight_offers_revalidation_and_validation(monkeypatch) -> None:
    import asyncio
    from datetime import date as real_date
    from unittest.mock import AsyncMock, MagicMock
    from app.services.duffel_service import DuffelFlightService

    class FakeDate(real_date):
        @classmethod
        def today(cls):
            return real_date(2026, 12, 23)

    monkeypatch.setattr("app.services.duffel_service._today", lambda: real_date(2026, 12, 23))

    service = DuffelFlightService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.duffel_api_token = "duffel_test_token"

    # Past date rejected immediately
    past_flights, _, past_warn = asyncio.run(
        service.search_flights("BLR", "BOM", departure_date="2026-12-01")
    )
    assert past_flights == []
    assert "past" in (past_warn or "").lower()

    # Valid future domestic search + offer revalidation + invalid offer filtering
    post_resp = MagicMock()
    post_resp.status_code = 201
    post_resp.raise_for_status = MagicMock()
    post_resp.json.return_value = {
        "data": {
            "offers": [
                {
                    "id": "off_valid_1",
                    "total_amount": "5400.00",
                    "total_currency": "INR",
                    "slices": [
                        {
                            "duration": "PT1H45M",
                            "segments": [
                                {
                                    "origin": {"iata_code": "BLR"},
                                    "destination": {"iata_code": "BOM"},
                                    "departing_at": "2027-01-15T09:00:00",
                                    "arriving_at": "2027-01-15T10:45:00",
                                    "operating_carrier": {"name": "IndiGo", "iata_code": "6E"},
                                    "flight_number": "6E501",
                                    "passengers": [{"baggages": [{"type": "checked", "quantity": 1}]}],
                                }
                            ],
                        }
                    ],
                },
                # Wrong route -> rejected
                {
                    "id": "off_wrong_route",
                    "total_amount": "4000.00",
                    "total_currency": "INR",
                    "slices": [
                        {
                            "segments": [
                                {
                                    "origin": {"iata_code": "DEL"},
                                    "destination": {"iata_code": "BOM"},
                                    "departing_at": "2027-01-15T09:00:00",
                                    "arriving_at": "2027-01-15T11:00:00",
                                }
                            ]
                        }
                    ],
                },
                # Invalid negative price -> rejected
                {
                    "id": "off_bad_price",
                    "total_amount": "-100",
                    "total_currency": "INR",
                    "slices": [
                        {
                            "segments": [
                                {
                                    "origin": {"iata_code": "BLR"},
                                    "destination": {"iata_code": "BOM"},
                                    "departing_at": "2027-01-15T12:00:00",
                                    "arriving_at": "2027-01-15T13:45:00",
                                }
                            ]
                        }
                    ],
                },
            ]
        }
    }

    reval_resp = MagicMock()
    reval_resp.status_code = 200
    reval_resp.json.return_value = {"data": {"id": "off_valid_1", "total_amount": "5550.00"}}

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post.return_value = post_resp
    mock_client.get.return_value = reval_resp
    monkeypatch.setattr("app.services.duffel_service.httpx.AsyncClient", lambda timeout: mock_client)

    flights, is_demo, warn = asyncio.run(
        service.search_flights("Bengaluru", "Mumbai", departure_date="2027-01-15", return_date="2027-01-18", travelers=2)
    )
    assert is_demo is False
    assert warn is not None and "simulated test data" in warn.lower()
    assert len(flights) == 1
    assert flights[0]["provider"] == "duffel"
    assert flights[0]["data_origin"] == "test_data"
    assert flights[0]["status_label"] == "Duffel Test Offer — Not Real Flight Inventory"
    assert flights[0]["is_estimate"] is True
    assert flights[0]["total_price"] == 5550.0
    assert flights[0]["currency"] == "INR"
    assert flights[0]["verification_status"] == "price_revalidated"
    assert flights[0]["baggage_allowance"] == "1x checked"


def test_duffel_error_handling_auth_rate_limit_timeout_malformed(monkeypatch) -> None:
    import asyncio
    import httpx
    from datetime import date as real_date
    from unittest.mock import AsyncMock, MagicMock
    from app.services.duffel_service import DuffelFlightService

    monkeypatch.setattr("app.services.duffel_service._today", lambda: real_date(2026, 12, 23))
    service = DuffelFlightService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.duffel_api_token = "bad_token"

    # Auth 401
    resp_401 = MagicMock(status_code=401)
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post.return_value = resp_401
    monkeypatch.setattr("app.services.duffel_service.httpx.AsyncClient", lambda timeout: mock_client)
    flights, _, warn = asyncio.run(service.search_flights("BLR", "BOM", departure_date="2027-01-15"))
    assert flights == []
    assert "authentication" in (warn or "").lower()

    # Malformed JSON
    resp_bad = MagicMock(status_code=200)
    resp_bad.raise_for_status = MagicMock()
    resp_bad.json.return_value = {"unexpected": "shape"}
    mock_client.post.return_value = resp_bad
    flights, _, warn = asyncio.run(service.search_flights("BLR", "BOM", departure_date="2027-01-15"))
    assert flights == []
    assert "malformed" in (warn or "").lower()

    # Timeout
    mock_client.post.side_effect = httpx.TimeoutException("timed out")
    flights, _, warn = asyncio.run(service.search_flights("BLR", "BOM", departure_date="2027-01-15"))
    assert flights == []
    assert "timed out" in (warn or "").lower()


def test_amadeus_hotel_offers_and_budget_integration(monkeypatch) -> None:
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from app.agents.final_agent import _calculate_budget
    from app.services.amadeus_service import AmadeusService

    service = AmadeusService()
    monkeypatch.setattr(service, "is_configured", lambda: True)
    service.settings.amadeus_client_id = "test_id"
    service.settings.amadeus_client_secret = "test_secret"

    token_resp = MagicMock(status_code=200)
    token_resp.raise_for_status = MagicMock()
    token_resp.json.return_value = {"access_token": "tok_123"}

    list_resp = MagicMock(status_code=200)
    list_resp.raise_for_status = MagicMock()
    list_resp.json.return_value = {"data": [{"hotelId": "HSBOM001", "name": "Taj Lands End"}]}

    offers_resp = MagicMock(status_code=200)
    offers_resp.raise_for_status = MagicMock()
    offers_resp.json.return_value = {
        "data": [
            {
                "available": True,
                "hotel": {"hotelId": "HSBOM001", "name": "Taj Lands End", "cityCode": "BOM"},
                "offers": [
                    {
                        "id": "OFF_H1",
                        "boardType": "BREAKFAST",
                        "room": {"typeEstimated": {"category": "DELUXE_ROOM"}},
                        "price": {"total": "24000.00", "currency": "INR", "taxes": [{"amount": "2000"}]},
                        "policies": {"cancellations": [{"deadline": "2027-01-13T23:59:00"}]},
                    }
                ],
            }
        ]
    }

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post.return_value = token_resp
    mock_client.get.side_effect = [list_resp, offers_resp]
    monkeypatch.setattr("app.services.amadeus_service.httpx.AsyncClient", lambda timeout: mock_client)

    hotels, _, warn = asyncio.run(
        service.search_hotels("Mumbai", "2027-01-15", "2027-01-18", guests=2, currency="INR")
    )
    assert warn is None
    assert len(hotels) == 1
    assert hotels[0]["verification_status"] == "Booking availability verified"
    assert hotels[0]["availability_verified"] is True
    assert hotels[0]["price_verified"] is True
    assert hotels[0]["total_stay_price"] == 24000.0
    assert hotels[0]["currency"] == "INR"

    budget = _calculate_budget(
        {
            "request": {
                "origin": "BLR",
                "destination": "BOM",
                "start_date": "2027-01-15",
                "end_date": "2027-01-18",
                "budget": 50000,
                "currency": "INR",
            },
            "flights": [
                {
                    "total_price": 5550.0,
                    "currency": "INR",
                    "data_origin": "live_api",
                    "is_estimate": False,
                    "verification_status": "price_revalidated",
                }
            ],
            "hotels": hotels,
            "itinerary": [],
        }
    )
    assert budget["accommodation"] == 24000.0
    assert budget["transport"] == 5550.0
    assert budget["total_estimated"] == 29550.0
    assert budget["within_budget"] is True


def test_duffel_default_base_url() -> None:
    from app.config import Settings

    s = Settings(_env_file=None)
    assert s.duffel_base_url == "https://api.duffel.com"


def test_test_mode_flights_excluded_from_sourced_budget_and_specific_itinerary() -> None:
    from app.agents.final_agent import _calculate_budget
    from app.agents.itinerary_agent import _demo_itinerary

    budget = _calculate_budget(
        {
            "request": {
                "origin": "BLR",
                "destination": "BOM",
                "start_date": "2027-01-15",
                "end_date": "2027-01-18",
                "budget": 30000,
                "currency": "INR",
            },
            "flights": [
                {
                    "total_price": 5550.0,
                    "currency": "INR",
                    "data_origin": "test_data",
                    "is_estimate": True,
                    "verification_status": "price_revalidated",
                }
            ],
            "hotels": [],
            "itinerary": [],
        }
    )
    assert budget["transport"] is None
    assert budget["total_estimated"] is None

    plan = _demo_itinerary(
        {"destination": "Mumbai (BOM)", "start_date": "2027-01-15", "end_date": "2027-01-17", "interests": ["heritage"]},
        3,
        flights=[],
    )
    text = str(plan)
    assert "Gateway of India" in text or "Kala Ghoda" in text
    assert "well-known public landmarks" not in text
    assert "neighborhood orientation" not in text.lower()


def test_itinerary_late_night_arrival_and_early_departure_bounds() -> None:
    from app.agents.itinerary_agent import _demo_itinerary, _enforce_flight_time_bounds

    # Late-night arrival at 23:38 should NOT schedule any 17:30 earlier evening activity
    flights = [
        {
            "arrival_time": "2027-01-15T23:38:00+05:30",
            "return_departure_time": "2027-01-17T08:00:00+05:30",
        }
    ]
    plan = _demo_itinerary(
        {"destination": "Mumbai (BOM)", "start_date": "2027-01-15", "end_date": "2027-01-17", "interests": ["heritage"]},
        3,
        flights=flights,
    )
    day1_acts = plan[0]["activities"]
    assert len(day1_acts) == 1
    assert day1_acts[0]["time"] == "23:38"
    assert "Late-Night Arrival" in plan[0]["theme"]

    # Early departure at 08:00 should drop conflicting 09:30 sightseeing on the last day
    last_day_acts = plan[-1]["activities"]
    assert len(last_day_acts) == 1
    assert last_day_acts[0]["time"] == "08:00"
    assert "Departure" in last_day_acts[0]["title"]

    # Chronological ordering check on custom unordered LLM output
    unordered = [
        {
            "day": 1,
            "date": "2027-01-15",
            "theme": "Day 1",
            "activities": [
                {"time": "18:00", "title": "Evening Stroll", "description": "Walk"},
                {"time": "10:00", "title": "Too Early Tour", "description": "Before arrival"},
                {"time": "14:00", "title": "Flight Arrival", "description": "Arrive"},
            ],
        }
    ]
    bounded = _enforce_flight_time_bounds(unordered, "2027-01-15T14:00:00", None)
    assert [a["time"] for a in bounded[0]["activities"]] == ["14:00", "18:00"]


def test_hotel_blog_and_guide_rejection() -> None:
    from app.agents.hotel_agent import is_generic_travel_article

    assert is_generic_travel_article("Mumbai Hotel Guide 2027", "https://example.com/guides/mumbai") is True
    assert is_generic_travel_article("Places to Stay in Goa", "https://example.com/blog/goa-stays") is True
    assert is_generic_travel_article("Top Hotels", "https://www.agoda.com/city/mumbai-in.html") is True
    assert is_generic_travel_article("Taj Mahal Palace", "https://www.tajhotels.com/en-in/taj/taj-mahal-palace-mumbai/") is False


def test_external_flight_and_hotel_search_links() -> None:
    from app.routes.travel import build_external_search_links

    links = build_external_search_links(
        {
            "origin": "Hyderabad (HYD)",
            "origin_iata": "HYD",
            "destination": "Mumbai (BOM)",
            "destination_iata": "BOM",
            "start_date": "2027-01-15",
            "end_date": "2027-01-18",
            "trip_type": "round_trip",
            "travelers": 2,
        }
    )
    assert links.flights_search_url is not None
    assert "google.com/travel/flights" in links.flights_search_url
    assert "HYD" in links.flights_search_url
    assert "BOM" in links.flights_search_url
    assert "2027-01-15" in links.flights_search_url
    assert "2027-01-18" in links.flights_search_url

    assert links.hotels_search_url is not None
    assert "google.com/travel/hotels" in links.hotels_search_url
    assert "Mumbai" in links.hotels_search_url
    assert "checkin=2027-01-15" in links.hotels_search_url
    assert "checkout=2027-01-18" in links.hotels_search_url
    assert "adults=2" in links.hotels_search_url

    # One-way flight link omits return date
    one_way = build_external_search_links(
        {
            "origin": "BLR",
            "destination": "DEL",
            "start_date": "2027-02-01",
            "end_date": "2027-02-05",
            "trip_type": "one_way",
            "travelers": 1,
        }
    )
    assert one_way.flights_search_url is not None
    assert "2027-02-01" in one_way.flights_search_url
    assert "2027-02-05" not in one_way.flights_search_url

    # Also verify /api/plan includes external_links in response
    resp = client.post(
        "/api/plan",
        json={
            "origin": "HYD",
            "destination": "BOM",
            "start_date": "2027-01-15",
            "end_date": "2027-01-18",
            "budget": 20000,
            "travelers": 2,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["external_links"]["flights_search_url"].startswith("https://www.google.com/travel/flights?")
    assert "checkin=2027-01-15" in body["external_links"]["hotels_search_url"]


def test_midnight_crossing_and_test_offers_excluded_from_itinerary() -> None:
    from app.agents.itinerary_agent import _demo_itinerary

    # Duffel test_data offer with 23:38 arrival must NOT dictate itinerary timing -> flexible
    test_only_flights = [
        {
            "departure_time": "2026-12-30T22:27:00",
            "arrival_time": "2026-12-31T00:12:00",
            "data_origin": "test_data",
            "is_estimate": True,
        }
    ]
    flex_plan = _demo_itinerary(
        {"destination": "Mumbai (BOM)", "start_date": "2026-12-30", "end_date": "2027-01-01", "interests": ["food"]},
        3,
        flights=test_only_flights,
    )
    assert flex_plan[0]["activities"][0]["time"] == "Flexible"
    assert "unconfirmed" in flex_plan[0]["activities"][0]["title"].lower()

    # Confirmed live flight crossing midnight: dep 2026-12-30 22:27, arr 2026-12-31 00:12
    live_midnight_flights = [
        {
            "departure_time": "2026-12-30T22:27:00",
            "arrival_time": "2026-12-31T00:12:00",
            "data_origin": "live_api",
            "is_estimate": False,
        }
    ]
    midnight_plan = _demo_itinerary(
        {"destination": "Mumbai (BOM)", "start_date": "2026-12-30", "end_date": "2027-01-01", "interests": ["food"]},
        3,
        flights=live_midnight_flights,
    )
    # Day 1 (2026-12-30) shows outbound flight, not arrival
    assert midnight_plan[0]["date"] == "2026-12-30"
    assert midnight_plan[0]["activities"][0]["time"] == "22:27"
    assert "Outbound Flight" in midnight_plan[0]["activities"][0]["title"]
    # Day 2 (2026-12-31) shows 00:12 arrival
    assert midnight_plan[1]["date"] == "2026-12-31"
    assert midnight_plan[1]["activities"][0]["time"] == "00:12"


def test_budget_hotel_guides_rejected_and_foreign_currency_preserved() -> None:
    from app.agents.final_agent import _calculate_budget
    from app.agents.hotel_agent import _normalize_hotels, is_generic_travel_article
    from app.models.schemas import HotelOption

    assert is_generic_travel_article("Budget Hotels in Goa", "https://example.com/budget-hotels/goa") is True

    raw = [
        HotelOption(
            name="Budget Hotels in Goa",
            source_url="https://example.com/budget-hotels/goa",
        ),
        HotelOption(
            name="Boutique Villa",
            location="Goa",
            estimated_price_per_night=120.0,
            currency="EUR",
            source_url="https://boutiquevilla.example.com/goa",
            summary="Small villa property in Assagao.",
        ),
    ]
    normalized = _normalize_hotels(raw, "2027-01-15", "2027-01-18", "2026-12-23T00:00:00Z")
    assert len(normalized) == 1
    assert normalized[0]["currency"] == "EUR"

    # Foreign EUR price must not be counted as INR in budget
    budget = _calculate_budget(
        {
            "request": {
                "origin": "BLR",
                "destination": "Goa",
                "start_date": "2027-01-15",
                "end_date": "2027-01-18",
                "budget": 30000,
                "currency": "INR",
            },
            "flights": [],
            "hotels": normalized,
            "itinerary": [],
        }
    )
    assert budget["currency"] == "INR"
    assert budget["accommodation"] is None


def test_frontend_future_flight_notice_present() -> None:
    resp = client.get("/static/js/script.js")
    assert resp.status_code == 200
    assert (
        "Live future flight schedules and bookable fares are not available through the currently configured free/test API access."
        in resp.text
    )
    assert "No specific hotel properties could be identified. Live availability and pricing are unavailable." in resp.text


