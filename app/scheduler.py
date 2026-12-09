"""Planificador equidistante (3 veces al día = cada 8 horas) con control de cuota mensual."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from app import config, database
from app.providers.flights import flight_provider

logger = logging.getLogger("aerosense.scheduler")


class PollScheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()
        self.last_tick_at: str | None = None

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name="aerosense-scheduler")
        logger.info("Scheduler SerpApi iniciado (3 veces/día cada 8h, presupuesto %s req/mes).", config.MONTHLY_REQUEST_BUDGET)

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Scheduler detenido.")

    async def run_trip_now(self, trip_id: int) -> dict[str, Any]:
        trip = database.get_trip(trip_id)
        if not trip:
            raise ValueError(f"Viaje {trip_id} no encontrado.")

        async with self._lock:
            result = await asyncio.to_thread(flight_provider.fetch_offers, trip)
            saved = database.save_scrape_result(
                trip_id=trip["id"],
                airline=result.airline,
                url=result.url,
                status=result.status,
                filter_active="serpapi_google_flights",
                duration_ms=result.duration_ms,
                fares=[f.to_dict() for f in result.fares],
                error_message=result.error_message,
                only_if_changed=True,
            )
            return {
                **saved,
                "url": result.url,
                "fares": [f.to_dict() for f in result.fares],
            }

    def _is_due(self, trip: dict[str, Any], now: datetime) -> bool:
        if not trip.get("active"):
            return False
        if not flight_provider.is_serpapi_configured():
            return False
        # Proteger el presupuesto mensual de 100 requests (3 veces/día * 30 días = 90)
        if database.count_monthly_requests() >= config.MONTHLY_REQUEST_BUDGET:
            return False
        last_run = trip.get("last_run")
        if not last_run:
            return True
        last_dt = datetime.fromisoformat(last_run["scraped_at"].replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        interval = timedelta(minutes=int(trip.get("interval_minutes", config.DEFAULT_INTERVAL_MINUTES)))
        return now >= last_dt + interval

    async def _loop(self) -> None:
        await asyncio.sleep(2)
        while not self._stop_event.is_set():
            try:
                now = datetime.now(timezone.utc)
                self.last_tick_at = now.replace(microsecond=0).isoformat()
                trips = database.list_trips()
                for trip in trips:
                    if self._stop_event.is_set():
                        break
                    if self._is_due(trip, now):
                        logger.info(
                            "Consultando SerpApi para viaje #%s (%s %s->%s)",
                            trip["id"],
                            trip["airline"],
                            trip["origin"],
                            trip["destination"],
                        )
                        try:
                            await self.run_trip_now(trip["id"])
                        except Exception as exc:
                            logger.exception("Error consultando viaje #%s: %s", trip["id"], exc)
            except Exception as exc:
                logger.exception("Error en ciclo del scheduler: %s", exc)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=60)
            except asyncio.TimeoutError:
                continue


scheduler = PollScheduler()
