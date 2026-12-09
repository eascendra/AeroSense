"""Pruebas unitarias para SerpApi (Google Flights), URLs y guardado por cambio."""

from pathlib import Path

from app import database
from app.providers.flights import build_booking_url, parse_serpapi_flights

SAMPLE_SERPAPI_PAYLOAD = {
    "best_flights": [
        {
            "price": 1685520,
            "total_duration": 510,
            "flights": [
                {
                    "airline": "Avianca",
                    "flight_number": "AV 9753",
                    "travel_class": "Economy",
                    "departure_airport": {"time": "2027-02-15 08:00"},
                    "arrival_airport": {"time": "2027-02-15 10:00"},
                },
                {
                    "airline": "Avianca",
                    "flight_number": "AV 85",
                    "travel_class": "Economy",
                    "departure_airport": {"time": "2027-02-15 12:00"},
                    "arrival_airport": {"time": "2027-02-15 19:30"},
                },
            ],
        }
    ],
    "other_flights": [
        {
            "price": 1923200,
            "total_duration": 540,
            "flights": [
                {
                    "airline": "Avianca",
                    "flight_number": "AV 9541",
                    "travel_class": "Economy",
                    "departure_airport": {"time": "2027-02-15 14:00"},
                    "arrival_airport": {"time": "2027-02-15 23:00"},
                }
            ],
        }
    ],
}


def test_parse_serpapi_flights():
    out_fares = parse_serpapi_flights(
        SAMPLE_SERPAPI_PAYLOAD,
        currency="COP",
        trip_type="round-trip",
        leg_prefix="OUT",
        leg_label="Ida (CTG → GRU)",
    )
    assert len(out_fares) == 2
    assert out_fares[0].price == 1685520.0
    assert out_fares[0].is_recommended is True
    assert out_fares[0].fare_name.startswith("#1 ")
    assert out_fares[0].fare_code.startswith("OUT_")
    assert any("Ida (CTG → GRU)" in b for b in out_fares[0].benefits)
    assert out_fares[1].fare_name.startswith("#2 ")

    ow_fares = parse_serpapi_flights(
        SAMPLE_SERPAPI_PAYLOAD,
        currency="COP",
        trip_type="one-way",
        leg_prefix="OW",
        leg_label="Solo ida (CTG → GRU)",
    )
    assert len(ow_fares) == 2
    assert ow_fares[0].fare_code.startswith("OW_")
    assert any("Solo ida" in b for b in ow_fares[0].benefits)


def test_build_booking_urls():
    av_url = build_booking_url(
        {
            "airline": "avianca",
            "origin": "CTG",
            "destination": "GRU",
            "departure_date": "2027-02-15",
            "return_date": "2027-07-20",
            "trip_type": "round-trip",
            "adults": 1,
            "cabin": "eco",
            "point_of_sale": "CO",
            "language": "ES",
        }
    )
    assert "booking.avianca.com/av/booking/avail" in av_url
    assert "from=CTG" in av_url and "to=GRU" in av_url


def test_save_only_when_price_changes_and_monthly_count(tmp_path: Path):
    db = tmp_path / "test.db"
    database.init_db(db)
    fares_v1 = [
        {"fare_code": "AV_9753_1S", "fare_name": "Avianca AV 9753", "currency": "COP", "price": 1685520.0, "is_recommended": True, "benefits": []}
    ]
    fares_v2 = [
        {"fare_code": "AV_9753_1S", "fare_name": "Avianca AV 9753", "currency": "COP", "price": 1710000.0, "is_recommended": True, "benefits": []}
    ]

    r1 = database.save_scrape_result(1, "avianca", "https://example.com", "ok", "serpapi_google_flights", 120, fares_v1, db_path=db)
    assert r1["changed"] is True

    r2 = database.save_scrape_result(1, "avianca", "https://example.com", "ok", "serpapi_google_flights", 110, fares_v1, db_path=db)
    assert r2["changed"] is False

    r3 = database.save_scrape_result(1, "avianca", "https://example.com", "ok", "serpapi_google_flights", 115, fares_v2, db_path=db)
    assert r3["changed"] is True

    assert database.count_monthly_requests(db_path=db) == 3
    history = database.get_fare_history(1, db_path=db)
    assert len(history) == 2
