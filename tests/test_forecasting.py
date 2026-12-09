"""Pruebas unitarias para el motor de predicción de series temporales."""

from app.forecasting import build_fare_forecast


def test_forecast_empty():
    result = build_fare_forecast([])
    assert result["points_count"] == 0
    assert result["summary"] is None
    assert result["forecast"] == []


def test_forecast_with_observations():
    obs = [
        {"scraped_at": "2026-12-09T15:00:00+00:00", "price": 1685520.0, "currency": "COP", "fare_code": "LIGHT", "fare_name": "Light"},
        {"scraped_at": "2026-12-09T15:10:00+00:00", "price": 1690000.0, "currency": "COP", "fare_code": "LIGHT", "fare_name": "Light"},
        {"scraped_at": "2026-12-09T15:20:00+00:00", "price": 1705000.0, "currency": "COP", "fare_code": "LIGHT", "fare_name": "Light"},
        {"scraped_at": "2026-12-09T15:30:00+00:00", "price": 1712000.0, "currency": "COP", "fare_code": "LIGHT", "fare_name": "Light"},
    ]
    result = build_fare_forecast(obs, horizon_steps=6, step_minutes=10)
    assert result["points_count"] == 4
    assert len(result["forecast"]) == 6
    assert result["summary"]["current_price"] == 1712000.0
    assert result["summary"]["trend_direction"] in ("alza", "estable")
    assert result["forecast"][0]["upper"] >= result["forecast"][0]["predicted"] >= result["forecast"][0]["lower"]
