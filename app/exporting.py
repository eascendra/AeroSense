"""Descarga individual de viajes en CSV o Excel."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app import database
from app.providers.flights import build_booking_url

CSV_COLUMNS = [
    "record_type",
    "trip_id",
    "airline",
    "origin",
    "destination",
    "departure_date",
    "return_date",
    "trip_type",
    "adults",
    "children",
    "infants",
    "cabin",
    "point_of_sale",
    "language",
    "interval_minutes",
    "active",
    "created_at",
    "updated_at",
    "search_url",
    "run_id",
    "run_status",
    "run_url",
    "filter_active",
    "fares_count",
    "changed",
    "duration_ms",
    "error_message",
    "fare_id",
    "fare_code",
    "fare_name",
    "currency",
    "price",
    "is_recommended",
    "benefits",
    "scraped_at",
]

TRIP_COLUMNS = [
    ("id", "ID"),
    ("airline", "Aerolínea"),
    ("origin", "Origen"),
    ("destination", "Destino"),
    ("departure_date", "Fecha salida"),
    ("return_date", "Fecha regreso"),
    ("trip_type", "Tipo de viaje"),
    ("adults", "Adultos"),
    ("children", "Niños"),
    ("infants", "Bebés"),
    ("cabin", "Cabina"),
    ("point_of_sale", "Punto de venta"),
    ("language", "Idioma"),
    ("interval_minutes", "Intervalo (min)"),
    ("active", "Activo"),
    ("created_at", "Creado"),
    ("updated_at", "Actualizado"),
    ("search_url", "Enlace"),
]

RUN_COLUMNS = [
    ("id", "ID consulta"),
    ("status", "Estado"),
    ("url", "URL"),
    ("filter_active", "Filtro"),
    ("fares_count", "Tarifas encontradas"),
    ("changed", "Precio cambió"),
    ("duration_ms", "Duración (ms)"),
    ("error_message", "Error"),
    ("scraped_at", "Fecha consulta"),
]

FARE_COLUMNS = [
    ("id", "ID tarifa"),
    ("run_id", "ID consulta"),
    ("fare_code", "Código"),
    ("fare_name", "Nombre"),
    ("currency", "Moneda"),
    ("price", "Precio"),
    ("is_recommended", "Recomendada"),
    ("benefits", "Beneficios"),
    ("scraped_at", "Fecha"),
]


class ExportError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def parse_trip_ids(raw: str) -> list[int]:
    ids: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise ExportError(400, f"Identificador de viaje no válido: {part}")
        trip_id = int(part)
        if trip_id not in seen:
            seen.add(trip_id)
            ids.append(trip_id)
    if not ids:
        raise ExportError(400, "Selecciona al menos un viaje.")
    if len(ids) > 50:
        raise ExportError(400, "Puedes descargar hasta 50 viajes a la vez.")
    return ids


def normalize_format(fmt: str) -> str:
    value = (fmt or "csv").strip().lower()
    if value == "excel":
        return "xlsx"
    if value not in {"csv", "xlsx"}:
        raise ExportError(400, "Formato no soportado. Usa csv o excel.")
    return value


def export_selected_trips(
    trip_ids: list[int],
    file_format: str,
    db_path: Path = database.DB_PATH,
) -> tuple[bytes, str, str]:
    """Devuelve (bytes, media_type, filename). Un archivo por viaje; varios viajes van en un ZIP."""
    fmt = normalize_format(file_format)
    bundles = [_load_bundle(trip_id, db_path) for trip_id in trip_ids]
    files = [(_filename(bundle["trip"], fmt), _render(bundle, fmt)) for bundle in bundles]

    if len(files) == 1:
        filename, payload = files[0]
        return payload, _media_type(fmt), filename

    buffer = io.BytesIO()
    used: set[str] = set()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for filename, payload in files:
            archive.writestr(_unique_name(filename, used), payload)
    label = "csv" if fmt == "csv" else "excel"
    return buffer.getvalue(), "application/zip", f"AeroSense_viajes_{label}.zip"


def _load_bundle(trip_id: int, db_path: Path) -> dict[str, Any]:
    trip = database.get_trip(trip_id, db_path)
    if not trip:
        raise ExportError(404, f"Viaje no encontrado: {trip_id}")
    trip = dict(trip)
    trip["search_url"] = build_booking_url(trip)
    runs = database.list_scrape_runs(trip_id, limit=100_000, db_path=db_path)
    fares = database.get_fare_history(trip_id, limit=100_000, db_path=db_path)
    return {"trip": trip, "runs": runs, "fares": fares}


def _render(bundle: dict[str, Any], fmt: str) -> bytes:
    if fmt == "csv":
        return _render_csv(bundle)
    return _render_xlsx(bundle)


def _render_csv(bundle: dict[str, Any]) -> bytes:
    trip = bundle["trip"]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\r\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerow(_csv_row("viaje", trip))
    for run in bundle["runs"]:
        writer.writerow(_csv_row("consulta", trip, run=run))
    for fare in bundle["fares"]:
        writer.writerow(_csv_row("tarifa", trip, fare=fare))
    return buffer.getvalue().encode("utf-8-sig")


def _csv_row(
    record_type: str,
    trip: dict[str, Any],
    run: dict[str, Any] | None = None,
    fare: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {column: "" for column in CSV_COLUMNS}
    row.update(
        {
            "record_type": record_type,
            "trip_id": trip.get("id"),
            "airline": trip.get("airline"),
            "origin": trip.get("origin"),
            "destination": trip.get("destination"),
            "departure_date": trip.get("departure_date"),
            "return_date": trip.get("return_date") or "",
            "trip_type": trip.get("trip_type"),
            "adults": trip.get("adults"),
            "children": trip.get("children"),
            "infants": trip.get("infants"),
            "cabin": trip.get("cabin"),
            "point_of_sale": trip.get("point_of_sale"),
            "language": trip.get("language"),
            "interval_minutes": trip.get("interval_minutes"),
            "active": _si_no(trip.get("active")),
            "created_at": trip.get("created_at"),
            "updated_at": trip.get("updated_at"),
            "search_url": trip.get("search_url") or "",
        }
    )
    if run:
        row.update(
            {
                "run_id": run.get("id"),
                "run_status": run.get("status"),
                "run_url": run.get("url"),
                "filter_active": run.get("filter_active") or "",
                "fares_count": run.get("fares_count"),
                "changed": _si_no(run.get("changed")),
                "duration_ms": run.get("duration_ms"),
                "error_message": run.get("error_message") or "",
                "scraped_at": run.get("scraped_at"),
            }
        )
    if fare:
        row.update(
            {
                "run_id": fare.get("run_id"),
                "fare_id": fare.get("id"),
                "fare_code": fare.get("fare_code"),
                "fare_name": fare.get("fare_name"),
                "currency": fare.get("currency"),
                "price": fare.get("price"),
                "is_recommended": _si_no(fare.get("is_recommended")),
                "benefits": _benefits(fare.get("benefits")),
                "scraped_at": fare.get("scraped_at"),
            }
        )
    return row


def _render_xlsx(bundle: dict[str, Any]) -> bytes:
    trip = bundle["trip"]
    workbook = Workbook()

    viaje = workbook.active
    viaje.title = "Viaje"
    _write_sheet(
        viaje,
        [label for _, label in TRIP_COLUMNS],
        [[_cell_value(key, trip.get(key)) for key, _ in TRIP_COLUMNS]],
    )

    consultas = workbook.create_sheet("Consultas")
    _write_sheet(
        consultas,
        [label for _, label in RUN_COLUMNS],
        [[_cell_value(key, run.get(key)) for key, _ in RUN_COLUMNS] for run in bundle["runs"]],
    )

    tarifas = workbook.create_sheet("Tarifas")
    fare_rows = []
    for fare in bundle["fares"]:
        values = []
        for key, _ in FARE_COLUMNS:
            value = fare.get(key)
            if key == "benefits":
                value = _benefits(value)
            values.append(_cell_value(key, value))
        fare_rows.append(values)
    _write_sheet(tarifas, [label for _, label in FARE_COLUMNS], fare_rows)

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _write_sheet(worksheet: Any, headers: list[str], rows: list[list[Any]]) -> None:
    worksheet.append(headers)
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        worksheet.append(row)
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for index, header in enumerate(headers, start=1):
        width = max(14, min(42, len(header) + 4))
        worksheet.column_dimensions[get_column_letter(index)].width = width


def _cell_value(key: str, value: Any) -> Any:
    if key in {"active", "changed", "is_recommended"}:
        return _si_no(value)
    if value is None:
        return ""
    return value


def _si_no(value: Any) -> str:
    return "si" if value in (True, 1, "1", "true", "True", "si", "sí") else "no"


def _benefits(value: Any) -> str:
    if isinstance(value, list):
        return " | ".join(str(item) for item in value)
    if value is None:
        return ""
    return str(value)


def _filename(trip: dict[str, Any], fmt: str) -> str:
    origin = _safe(str(trip.get("origin") or "ORG"))
    destination = _safe(str(trip.get("destination") or "DST"))
    departure = _safe(str(trip.get("departure_date") or "fecha"))
    trip_id = trip.get("id")
    return f"AeroSense_{trip_id}_{origin}-{destination}_{departure}.{fmt}"


def _safe(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in value.strip())
    return cleaned or "viaje"


def _unique_name(filename: str, used: set[str]) -> str:
    if filename not in used:
        used.add(filename)
        return filename
    stem, dot, ext = filename.rpartition(".")
    number = 2
    while True:
        candidate = f"{stem}-{number}.{ext}" if dot else f"{filename}-{number}"
        if candidate not in used:
            used.add(candidate)
            return candidate
        number += 1


def _media_type(fmt: str) -> str:
    if fmt == "csv":
        return "text/csv; charset=utf-8"
    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
