"""La contraseña del operador bloquea lo que gasta SerpApi y deja la lectura abierta."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import config, database
from app.scheduler import scheduler

TRIP = {
    "airline": "avianca",
    "origin": "CTG",
    "destination": "GRU",
    "departure_date": "2027-02-15",
    "return_date": "2027-07-20",
    "trip_type": "round-trip",
    "adults": 1,
    "cabin": "eco",
    "point_of_sale": "CO",
    "interval_minutes": 480,
}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(database, "init_db", lambda *args, **kwargs: None)
    monkeypatch.setattr(database, "list_trips", lambda *args, **kwargs: [])
    monkeypatch.setattr(database, "count_monthly_requests", lambda *args, **kwargs: 0)
    monkeypatch.setattr(scheduler, "start", lambda *args, **kwargs: None)

    async def _stop():
        return None

    monkeypatch.setattr(scheduler, "stop", _stop)
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "")

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _fake_trip(data: dict) -> dict:
    return {
        "id": 7,
        "children": 0,
        "infants": 0,
        "language": "ES",
        "active": True,
        **data,
    }


def test_without_password_writes_stay_open(client, monkeypatch):
    monkeypatch.setattr(database, "create_trip", lambda data, db_path=None: _fake_trip(data))
    session = client.get("/api/auth/session")
    assert session.status_code == 200
    assert session.json() == {"required": False, "authenticated": True}
    created = client.post("/api/trips", json=TRIP)
    assert created.status_code == 201
    assert client.get("/api/trips").status_code == 200


def test_password_blocks_writes_until_login(client, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "frase-larga")
    monkeypatch.setattr(database, "create_trip", lambda data, db_path=None: _fake_trip(data))

    async def fake_run(trip_id: int):
        return {"status": "ok", "changed": False, "fares_count": 1, "error_message": None, "trip_id": trip_id}

    monkeypatch.setattr(scheduler, "run_trip_now", fake_run)
    monkeypatch.setattr(database, "get_trip", lambda trip_id, db_path=None: {"id": trip_id} if trip_id == 1 else None)
    monkeypatch.setattr(database, "delete_trip", lambda trip_id, db_path=None: True)

    assert client.get("/api/auth/session").json()["required"] is True
    assert client.get("/api/trips").status_code == 200
    assert client.post("/api/trips", json=TRIP).status_code == 401
    assert client.post("/api/trips/1/scrape").status_code == 401
    assert client.delete("/api/trips/1").status_code == 401
    assert client.patch("/api/trips/1", json={"active": False}).status_code == 401

    wrong = client.post("/api/auth/login", json={"password": "otra"})
    assert wrong.status_code == 401

    ok = client.post("/api/auth/login", json={"password": "frase-larga"})
    assert ok.status_code == 200
    assert ok.json()["authenticated"] is True
    assert "httponly" in ok.headers["set-cookie"].lower()
    assert "frase-larga" not in ok.headers["set-cookie"]

    assert client.post("/api/trips", json=TRIP).status_code == 201
    assert client.post("/api/trips/1/scrape").status_code == 200
    assert client.delete("/api/trips/1").status_code == 200

    client.post("/api/auth/logout")
    assert client.post("/api/trips", json=TRIP).status_code == 401
    assert client.get("/api/trips").status_code == 200
