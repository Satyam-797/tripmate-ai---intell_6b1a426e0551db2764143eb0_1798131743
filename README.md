# TripMate AI

## 🌐 Live Demo

**Try the deployed application here:**

[Launch TripMate AI](https://tripmate-ai-g8d2.onrender.com)

The application is deployed on Render using Docker and connected to Render PostgreSQL.

## Project Overview

# TripMate AI – Intelligent Multi-Agent Travel Planning and Recommendation System

An AI-powered travel planning web application built with FastAPI, LangChain, LangGraph, Groq, Tavily, AviationStack, Duffel, Amadeus, SQLAlchemy, Alembic, and PostgreSQL.

## Provider Architecture

- **Flights (`FLIGHT_PROVIDER=auto`):**
  1. **Duffel API v2** (`DUFFEL_API_TOKEN`) — Primary dated flight offers (`POST /air/offer_requests`) and offer price revalidation (`GET /air/offers/{id}`). Base URL: `https://api.duffel.com` (test vs. live mode is determined by your Duffel API token).
  2. **Amadeus Flight Offers Search v2** (`AMADEUS_CLIENT_ID`, `AMADEUS_CLIENT_SECRET`) — Alternative dated flight offers (`GET /v2/shopping/flight-offers`). Sandbox: `https://test.api.amadeus.com` | Live: `https://api.amadeus.com`.
  3. **AviationStack Free Plan** (`AVIATIONSTACK_API_KEY`) — Current-day flight schedule/status tracking (`/v1/flights`) only. Future dates return an explicit limitation notice when no offer provider is configured.
- **Hotels (`HOTEL_PROVIDER=auto`):**
  1. **Amadeus Hotel List v1 & Hotel Offers Search v3** — Date-specific hotel availability, room types, total stay pricing, and cancellation policies (`Booking availability verified`).
  2. **Tavily Search API** (`TAVILY_API_KEY`) — Supplementary property web research (`Unverified search result`, never treated as live room inventory).

## Setup (Windows 11 / PowerShell)

1. Activate your virtual environment:
   ```powershell
   C:\Users\Satyam\TripMate_AI_venv\Scripts\Activate.ps1
   ```
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Configure environment variables:
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in `GROQ_API_KEY`, `TAVILY_API_KEY`, `AVIATIONSTACK_API_KEY`, `DATABASE_URL`, and optionally `DUFFEL_API_TOKEN` or `AMADEUS_CLIENT_ID`/`AMADEUS_CLIENT_SECRET`.
4. Run database migrations:
   ```powershell
   alembic upgrade head
   ```

## Run Locally

```powershell
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000` in your browser. Health check is at `GET /health`.

## Run Tests

```powershell
python -m pytest -v
```
All automated tests in `tests/test_api.py` use mocked external HTTP responses so no paid API calls are consumed during `pytest`.

## Docker

```powershell
docker build -t tripmate-ai .
docker run --env-file .env -p 8000:8000 tripmate-ai
```

## Known Limitations

- **AviationStack Free Plan:** Does not support future-date schedules or ticket prices.
- **Tavily Search:** Provides web snippets only, not confirmed room availability or bookable prices.
- **Sandbox vs. Production:** Duffel uses `https://api.duffel.com` with test tokens (`duffel_test_...`) for sandbox mode and live tokens (`duffel_live_...`) for production. Amadeus (`test.api.amadeus.com`) sandbox returns test/simulated inventory; production credentials are required for live GDS/NDC ticketing.
