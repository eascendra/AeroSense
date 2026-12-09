"""Motor de predicción de series temporales para tarifas aéreas."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def build_fare_forecast(
    observations: list[dict[str, Any]],
    horizon_steps: int = 12,
    step_minutes: int = 10,
    alpha: float = 0.45,
    beta: float = 0.2,
) -> dict[str, Any]:
    """Calcula estadísticas y pronóstico de serie temporal (Holt Linear Trend).

    Devuelve puntos históricos, puntos pronosticados con banda de confianza (95%),
    tendencia y métricas resumen.
    """
    if not observations:
        return {
            "method": "holt_linear_trend",
            "points_count": 0,
            "currency": "COP",
            "summary": None,
            "history": [],
            "forecast": [],
        }

    ordered = sorted(observations, key=lambda o: o["scraped_at"])
    prices = [float(o["price"]) for o in ordered]
    currency = ordered[-1].get("currency", "COP")
    last_dt = _parse_iso(ordered[-1]["scraped_at"])

    n = len(prices)
    current_price = prices[-1]
    min_price = min(prices)
    max_price = max(prices)
    avg_price = sum(prices) / n

    # Volatilidad (desviación estándar muestral)
    if n >= 2:
        variance = sum((p - avg_price) ** 2 for p in prices) / (n - 1)
        std_dev = math.sqrt(variance)
    else:
        std_dev = 0.0

    # Suavizado exponencial doble de Holt
    level = prices[0]
    trend = (prices[1] - prices[0]) if n >= 2 else 0.0
    residuals: list[float] = []

    for i in range(1, n):
        pred = level + trend
        residuals.append(prices[i] - pred)
        prev_level = level
        level = alpha * prices[i] + (1.0 - alpha) * (level + trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * trend

    # Amortiguación suave de la tendencia para evitar extrapolaciones extremas
    phi = 0.85

    if residuals:
        rmse = math.sqrt(sum(r * r for r in residuals) / len(residuals))
    else:
        rmse = current_price * 0.015  # 1.5% banda base cuando solo hay 1 observación

    forecast_points: list[dict[str, Any]] = []
    damped_sum = 0.0
    for h in range(1, horizon_steps + 1):
        damped_sum += phi**h
        predicted = max(0.0, level + damped_sum * trend)
        margin = 1.96 * rmse * math.sqrt(h)
        lower = max(0.0, predicted - margin)
        upper = predicted + margin
        ts = (last_dt + timedelta(minutes=step_minutes * h)).replace(microsecond=0).isoformat()
        forecast_points.append(
            {
                "timestamp": ts,
                "step": h,
                "predicted": round(predicted, 2),
                "lower": round(lower, 2),
                "upper": round(upper, 2),
            }
        )

    final_pred = forecast_points[-1]["predicted"] if forecast_points else current_price
    pct_change = ((final_pred - current_price) / current_price * 100.0) if current_price > 0 else 0.0
    if pct_change > 0.5:
        direction = "alza"
    elif pct_change < -0.5:
        direction = "baja"
    else:
        direction = "estable"

    return {
        "method": "holt_linear_trend",
        "points_count": n,
        "currency": currency,
        "summary": {
            "current_price": round(current_price, 2),
            "min_price": round(min_price, 2),
            "max_price": round(max_price, 2),
            "avg_price": round(avg_price, 2),
            "std_dev": round(std_dev, 2),
            "predicted_end_price": round(final_pred, 2),
            "expected_change_pct": round(pct_change, 2),
            "trend_direction": direction,
        },
        "history": [
            {
                "timestamp": o["scraped_at"],
                "price": round(float(o["price"]), 2),
                "fare_code": o["fare_code"],
                "fare_name": o["fare_name"],
            }
            for o in ordered
        ],
        "forecast": forecast_points,
    }
