"""Aplicación FastAPI principal de AeroSense (SerpApi + AviationStack + SQLite)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app import config, database
from app.auth import COOKIE_NAME, LoginRequest, cookie_params, operator_authenticated, passwords_match, require_operator, session_token
from app.exporting import ExportError, export_selected_trips, parse_trip_ids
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
    if config.running_on_render() and not config.DATABASE_URL:
        raise RuntimeError(
            "Falta DATABASE_URL. En Render pega la cadena Session pooler de Supabase "
            "(host pooler.supabase.com, puerto 5432)."
        )
    if config.running_on_render() and not config.ADMIN_PASSWORD:
        raise RuntimeError(
            "Falta ADMIN_PASSWORD. Sin esa contraseña cualquiera puede crear viajes y gastar tu cuota de SerpApi."
        )
    database.init_db()
    scheduler.start()
    yield
    await scheduler.stop()


app = FastAPI(
    title="AeroSense",
    version="0.5.0",
    description="Monitoreo 3 veces/día (cada 8h) y predicción de tarifas con SerpApi + AviationStack.",
    lifespan=lifespan,
)

# La cookie de sesión solo viaja entre sitios si el origen está escrito tal cual, no con "*".
_cors_allows_credentials = "*" not in config.CORS_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=_cors_allows_credentials,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


def _session_payload(request: Request) -> dict[str, bool]:
    required = bool(config.ADMIN_PASSWORD)
    return {"required": required, "authenticated": operator_authenticated(request)}


def _apply_session_cookie(response: JSONResponse, request: Request) -> None:
    response.set_cookie(
        COOKIE_NAME,
        session_token(config.ADMIN_PASSWORD),
        max_age=60 * 60 * 24 * 14,
        httponly=True,
        path="/",
        **cookie_params(request),
    )


@app.get("/api/auth/session")
def api_auth_session(request: Request) -> dict[str, bool]:
    return _session_payload(request)


@app.post("/api/auth/login")
def api_auth_login(payload: LoginRequest, request: Request) -> JSONResponse:
    if not config.ADMIN_PASSWORD:
        return JSONResponse({"required": False, "authenticated": True})
    if not passwords_match(payload.password, config.ADMIN_PASSWORD):
        raise HTTPException(status_code=401, detail="Contraseña incorrecta.")
    response = JSONResponse({"required": True, "authenticated": True})
    _apply_session_cookie(response, request)
    return response


@app.post("/api/auth/logout")
def api_auth_logout(request: Request) -> JSONResponse:
    response = JSONResponse(_session_payload(request) | {"authenticated": not bool(config.ADMIN_PASSWORD)})
    params = cookie_params(request)
    response.delete_cookie(
        COOKIE_NAME,
        path="/",
        samesite=str(params["samesite"]),
        secure=bool(params["secure"]),
    )
    return response


@app.get("/api/health")
def health() -> dict[str, Any]:
    used = database.count_monthly_requests()
    return {
        "status": "ok",
        "version": "0.5.0",
        "database": "supabase" if config.DATABASE_URL else str(config.DB_PATH),
        "database_backend": "supabase" if config.DATABASE_URL else "sqlite",
        "serpapi_configured": flight_provider.is_serpapi_configured(),
        "aviationstack_configured": flight_provider.is_aviationstack_configured(),
        "monthly_requests_used": used,
        "monthly_request_budget": config.MONTHLY_REQUEST_BUDGET,
        "default_interval_minutes": config.DEFAULT_INTERVAL_MINUTES,
        "scheduler_running": scheduler.is_running,
        "last_tick_at": scheduler.last_tick_at,
        "airlines": list_airlines(),
    }


@app.get("/api/export")
def api_export(
    trip_ids: str = Query(..., description="IDs de viajes separados por coma"),
    file_format: str = Query(default="csv", alias="format"),
) -> Response:
    try:
        ids = parse_trip_ids(trip_ids)
        payload, media_type, filename = export_selected_trips(ids, file_format)
    except ExportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/trips")
def api_list_trips() -> dict[str, Any]:
    trips = database.list_trips()
    for t in trips:
        t["search_url"] = build_booking_url(t)
    return {"trips": trips}


@app.post("/api/trips", status_code=201)
def api_create_trip(payload: TripCreate, _: None = Depends(require_operator)) -> dict[str, Any]:
    if payload.airline.lower() not in AIRLINES:
        raise HTTPException(
            status_code=400,
            detail=f"Aerolínea no soportada: {payload.airline}. Usa: {', '.join(AIRLINES)}",
        )
    trip = database.create_trip(payload.model_dump())
    trip["search_url"] = build_booking_url(trip)
    return trip


@app.patch("/api/trips/{trip_id}")
def api_update_trip(trip_id: int, payload: TripUpdate, _: None = Depends(require_operator)) -> dict[str, Any]:
    existing = database.get_trip(trip_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")
    updated = database.update_trip(trip_id, payload.model_dump(exclude_none=True))
    assert updated is not None
    updated["search_url"] = build_booking_url(updated)
    return updated


@app.delete("/api/trips/{trip_id}")
def api_delete_trip(trip_id: int, _: None = Depends(require_operator)) -> dict[str, Any]:
    deleted = database.delete_trip(trip_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Viaje no encontrado.")
    return {"deleted": True, "id": trip_id}


@app.post("/api/trips/{trip_id}/scrape")
async def api_poll_now(trip_id: int, _: None = Depends(require_operator)) -> dict[str, Any]:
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
