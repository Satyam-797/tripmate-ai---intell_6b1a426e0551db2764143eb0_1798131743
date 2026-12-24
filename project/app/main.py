"""FastAPI application entry point for TripMate AI."""

import asyncio
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database.connection import check_db_health
from app.routes.travel import router as travel_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(travel_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Health check endpoint including database connectivity status."""
    db_status = await check_db_health()
    return {"status": "ok", "app": settings.app_name, **db_status}
