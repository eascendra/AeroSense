"""Descarga individual de viajes y compatibilidad SQLite/Supabase."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import openpyxl

from app import config, database
from app.database import normalize_database_url, split_sql
from app.exporting import ExportError, export_selected_trips, parse_trip_ids


def _sample_fare(price: float) -> dict:
    return {
        "fare_code": "OUT_AV_1",
        "fare_name": "Avianca AV 1",
        "currency": "COP",
        "price": price,
        "is_recommended": True,
        "benefits": ["Equipaje de mano", "Cambio con cargo"],
    }


def test_export_one_trip_csv_and_excel(tmp_path: Path):
    db = tmp_path / "export.db"
    database.init_db(db)
    database.save_scrape_result(
        1,
        "avianca",
        "https://example.com/vuelo",
        "ok",
        "serpapi_google_flights",
        90,
        [_sample_fare(1685520.0)],
        db_path=db,
    )

    csv_bytes, csv_type, csv_name = export_selected_trips([1], "csv", db_path=db)
    assert csv_type.startswith("text/csv")
    assert csv_name == "AeroSense_1_CTG-GRU_2027-02-15.csv"
    text = csv_bytes.decode("utf-8-sig")
    assert "viaje" in text
    assert "consulta" in text
    assert "tarifa" in text
    assert "1685520" in text
    assert "CTG" in text
    assert "Equipaje de mano" in text

    xlsx_bytes, xlsx_type, xlsx_name = export_selected_trips([1], "excel", db_path=db)
    assert xlsx_name.endswith(".xlsx")
    assert "spreadsheetml" in xlsx_type
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    assert workbook.sheetnames == ["Viaje", "Consultas", "Tarifas"]
    assert workbook["Viaje"]["B2"].value == "avianca"
    assert float(workbook["Tarifas"]["F2"].value) == 1685520.0
    assert "Equipaje de mano" in str(workbook["Tarifas"]["H2"].value)


def test_export_several_trips_is_a_zip_of_individual_files(tmp_path: Path):
    db = tmp_path / "export-many.db"
    database.init_db(db)
    second = database.create_trip(
        {
            "airline": "klm",
            "origin": "BOG",
            "destination": "AMS",
            "departure_date": "2027-03-01",
            "return_date": "2027-03-20",
            "trip_type": "round-trip",
            "adults": 1,
            "children": 0,
            "infants": 0,
            "cabin": "eco",
            "point_of_sale": "CO",
            "language": "ES",
            "interval_minutes": 480,
            "active": True,
        },
        db_path=db,
    )
    payload, media, name = export_selected_trips([1, second["id"]], "csv", db_path=db)
    assert media == "application/zip"
    assert name == "AeroSense_viajes_csv.zip"
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = archive.namelist()
        assert len(names) == 2
        joined = "\n".join(archive.read(item).decode("utf-8-sig") for item in names)
        assert "CTG" in joined
        assert "AMS" in joined


def test_export_rejects_unknown_trip(tmp_path: Path):
    db = tmp_path / "missing.db"
    database.init_db(db)
    try:
        export_selected_trips([99], "csv", db_path=db)
    except ExportError as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("debía fallar")


def test_parse_trip_ids_keeps_order_and_rejects_garbage():
    assert parse_trip_ids("2, 1, 2") == [2, 1]
    try:
        parse_trip_ids("1,abc")
    except ExportError as exc:
        assert exc.status_code == 400
    else:
        raise AssertionError("debía fallar")


def test_sqlite_path_stays_local_when_database_url_is_set(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", "postgresql://example.supabase.co/postgres")
    db = tmp_path / "local.db"
    assert database._uses_postgres(db) is False
    database.init_db(db)
    assert database.get_trip(1, db_path=db)["origin"] == "CTG"
    assert database._uses_postgres(config.DB_PATH) is True


def test_normalize_database_url_forces_ssl_and_scheme():
    url = normalize_database_url(
        "postgres://postgres.abc:secret@aws-0-us-east-1.pooler.supabase.com:5432/postgres"
    )
    assert url.startswith("postgresql://")
    assert url.endswith("sslmode=require") or "sslmode=require" in url
    again = normalize_database_url(url)
    assert again.count("sslmode=") == 1


def test_migration_sql_keeps_the_rls_block_together():
    script = (config.ROOT_DIR / "supabase" / "migrations" / "20261209200000_aerosense_init.sql").read_text(
        encoding="utf-8"
    )
    statements = split_sql(script)
    assert any("CREATE TABLE IF NOT EXISTS public.trips" in stmt for stmt in statements)
    revoke_blocks = [stmt for stmt in statements if "REVOKE ALL" in stmt]
    assert len(revoke_blocks) == 1
    assert "DO $$" in revoke_blocks[0]
    assert revoke_blocks[0].strip().endswith("$$")
