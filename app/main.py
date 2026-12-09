"""Aplicación FastAPI principal de AeroSense (SerpApi + AviationStack + SQLite)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import config, database
from app.forecasting import build_fare_forecast
from app.models import TripCreate, TripUpdate
from app.providers.flights import AIRLINES, build_booking_url, flight_provider, list_airlines
from app.scheduler import scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

STATIC_DIR = config.ROOT_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    database.init_db()
    scheduler.start()
    yield
    await scheduler.stop()


app = FastAPI(
    title="AeroSense",
    version="0.4.0",
    description="Monitoreo 3 veces/día (cada 8h) y predicción de tarifas con SerpApi + AviationStack.",
    lifespan=lifespan,
)

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    used = database.count_monthly_requests()
    return {
        "status": "ok",
        "version": "0.4.0",
        "database": str(config.DB_PATH),
        "serpapi_configured": flight_provider.is_serpapi_configured(),
        "aviationstack_configured": flight_provider.is_aviationstack_configured(),
        "monthly_requests_used": used,
        "monthly_request_budget": config.MONTHLY_REQUEST_BUDGET,
        "default_interval_minutes": config.DEFAULT_INTERVAL_MINUTES,
        "scheduler_running": scheduler.is_running,
        "last_tick_at": scheduler.last_tick_at,
        "airlines": list_airlines(),
    }


@app.get("/api/trips")
def api_list_trips() -> dict[str, Any]:
    trips = database.list_trips()
    for t in trips:
        t["search_url"] = build_booking_url(t)
    return {"trips": trips}


@app.post("/api/trips", status_code=201)
def api_create_trip(payload: TripCreate) -> dict[str, Any]:
    if payload.airline.lower() not in AIRLINES:
        raise HTTPException(
            status_code=400,
            detail=f"Aerolínea no soportada: {payload.airline}. Usa: {', '.join(AIRLINES)}",
        )
    trip = database.create_trip(payload.model_dump())
    trip["search_url"] = build_booking_url(trip)
    return trip


@app.patch("/api/trips/{trip_id}")
def api_update_trip(trip_id: int, payload: TripUpdate) -> dict[str, Any]:
    existing = database.get_trip(trip_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")
    updated = database.update_trip(trip_id, payload.model_dump(exclude_none=True))
    assert updated is not None
    updated["search_url"] = build_booking_url(updated)
    return updated


@app.delete("/api/trips/{trip_id}")
def api_delete_trip(trip_id: int) -> dict[str, Any]:
    deleted = database.delete_trip(trip_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")
    return {"deleted": True, "id": trip_id}


@app.post("/api/trips/{trip_id}/scrape")
async def api_poll_now(trip_id: int) -> dict[str, Any]:
    if not database.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")
    return await scheduler.run_trip_now(trip_id)


@app.get("/api/trips/{trip_id}/runs")
def api_trip_runs(trip_id: int, limit: int = Query(default=20, ge=1, le=200)) -> dict[str, Any]:
    if not database.get_trip(trip_id):
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")
    return {"runs": database.list_scrape_runs(trip_id, limit=limit)}


@app.get("/api/trips/{trip_id}/forecast")
def api_trip_forecast(
    trip_id: int,
    fare_code: str | None = Query(default=None),
    horizon_steps: int = Query(default=12, ge=3, le=90),
) -> dict[str, Any]:
    trip = database.get_trip(trip_id)
    if not trip:
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")

    all_history = database.get_fare_history(trip_id)
    available_fares = sorted({row["fare_code"] for row in all_history})

    selected_code = fare_code.upper() if fare_code else (available_fares[0] if available_fares else None)
    filtered = [r for r in all_history if r["fare_code"].upper() == selected_code] if selected_code else []

    forecast = build_fare_forecast(
        observations=filtered,
        horizon_steps=horizon_steps,
        step_minutes=int(trip.get("interval_minutes", config.DEFAULT_INTERVAL_MINUTES)),
    )

    series_by_fare: dict[str, list[dict[str, Any]]] = {}
    for row in all_history:
        series_by_fare.setdefault(row["fare_code"], []).append(
            {
                "timestamp": row["scraped_at"],
                "price": row["price"],
                "fare_name": row["fare_name"],
            }
        )

    return {
        "trip": trip,
        "available_fares": available_fares,
        "selected_fare": selected_code,
        "series_by_fare": series_by_fare,
        "forecast": forecast,
    }
