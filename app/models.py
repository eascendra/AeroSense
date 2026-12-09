"""Esquemas Pydantic para la API de AeroSense."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TripCreate(BaseModel):
    airline: str = Field(default="avianca", description="Código de aerolínea (avianca, klm)")
    origin: str = Field(..., min_length=3, max_length=3, description="Código IATA origen, ej. CTG")
    destination: str = Field(..., min_length=3, max_length=3, description="Código IATA destino, ej. GRU")
    departure_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Fecha salida YYYY-MM-DD")
    return_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Fecha regreso YYYY-MM-DD")
    trip_type: str = Field(default="round-trip", description="round-trip o one-way")
    adults: int = Field(default=1, ge=1, le=9)
    children: int = Field(default=0, ge=0, le=9)
    infants: int = Field(default=0, ge=0, le=9)
    cabin: str = Field(default="eco", description="eco o business")
    point_of_sale: str = Field(default="CO", min_length=2, max_length=3)
    language: str = Field(default="ES", min_length=2, max_length=5)
    interval_minutes: int = Field(default=480, ge=60, le=1440, description="480 min = cada 8h (3 veces/día)")
    active: bool = Field(default=True)


class TripUpdate(BaseModel):
    origin: str | None = Field(default=None, min_length=3, max_length=3)
    destination: str | None = Field(default=None, min_length=3, max_length=3)
    departure_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    return_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    trip_type: str | None = None
    adults: int | None = Field(default=None, ge=1, le=9)
    children: int | None = Field(default=None, ge=0, le=9)
    infants: int | None = Field(default=None, ge=0, le=9)
    cabin: str | None = None
    point_of_sale: str | None = None
    language: str | None = None
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    active: bool | None = None
