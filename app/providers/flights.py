"""Proveedor de tarifas con SerpApi (Google Flights) + soporte opcional AviationStack."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx

from app import config

SERPAPI_URL = "https://serpapi.com/search.json"
AVIATIONSTACK_URL = "http://api.aviationstack.com/v1/flights"

AIRLINES: dict[str, dict[str, str]] = {
    "avianca": {"code": "avianca", "iata": "AV", "name": "Avianca"},
    "klm": {"code": "klm", "iata": "KL", "name": "KLM"},
    "all": {"code": "all", "iata": "", "name": "Todas las aerolíneas"},
}

# Google Flights travel_class: 1=Economy, 2=Premium economy, 3=Business, 4=First
SERPAPI_CABIN_MAP: dict[str, int] = {
    "eco": 1,
    "economy": 1,
    "premium": 2,
    "business": 3,
    "first": 4,
}


@dataclass
class OfferFare:
    fare_code: str
    fare_name: str
    currency: str
    price: float
    is_recommended: bool = False
    benefits: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fare_code": self.fare_code,
            "fare_name": self.fare_name,
            "currency": self.currency,
            "price": self.price,
            "is_recommended": self.is_recommended,
            "benefits": self.benefits,
        }


@dataclass
class FetchResult:
    airline: str
    url: str
    status: str  # "ok" | "empty" | "error"
    fares: list[OfferFare] = field(default_factory=list)
    duration_ms: int = 0
    error_message: str | None = None


def list_airlines() -> list[dict[str, Any]]:
    return [
        {"code": info["code"], "iata": info["iata"], "name": info["name"], "supported": True}
        for info in AIRLINES.values()
    ]


def build_booking_url(trip: dict[str, Any]) -> str:
    """Construye el enlace directo para abrir la página de la aerolínea con los parámetros del viaje."""
    airline = trip.get("airline", "avianca").lower()
    origin = trip["origin"].upper()
    destination = trip["destination"].upper()
    departure = trip["departure_date"]
    ret = trip.get("return_date")
    trip_type = trip.get("trip_type", "round-trip")
    adults = trip.get("adults", 1)
    children = trip.get("children", 0)
    infants = trip.get("infants", 0)
    cabin = trip.get("cabin", "eco").lower()
    pos = trip.get("point_of_sale", "CO").upper()
    lang = trip.get("language", "ES").upper()

    if airline == "avianca":
        params: dict[str, Any] = {
            "departureDate": departure,
            "tripType": trip_type,
            "platform": "WEBB2C",
            "from": origin,
            "to": destination,
            "nbAdults": adults,
            "nbYoungs": 0,
            "nbChildren": children,
            "nbInfants": infants,
            "language": lang,
            "pointOfSale": pos,
            "promoCode": "",
            "FriendlyIDNegoF": "",
            "selectedCabin": "eco" if cabin in ("eco", "economy") else cabin,
            "overrides": json.dumps(
                {"useHPP": "true", "useAvCheckout": "false"}, separators=(",", ":")
            ),
        }
        if trip_type == "round-trip" and ret:
            params["returnDate"] = ret
        return f"https://booking.avianca.com/av/booking/avail?{urlencode(params)}"

    if airline == "klm":
        params = {
            "origin": origin,
            "destination": destination,
            "departureDate": departure,
            "adults": adults,
            "cabinClass": "BUSINESS" if cabin == "business" else "ECONOMY",
        }
        if trip_type == "round-trip" and ret:
            params["returnDate"] = ret
        return f"https://www.klm.com.co/search/offers?{urlencode(params)}"

    q = f"Flights from {origin} to {destination} on {departure}"
    if trip_type == "round-trip" and ret:
        q += f" returning {ret}"
    return f"https://www.google.com/travel/flights?{urlencode({'q': q})}"


def parse_serpapi_flights(
    payload: dict[str, Any],
    currency: str = "COP",
    trip_type: str = "round-trip",
    leg_prefix: str = "OW",
    leg_label: str | None = None,
) -> list[OfferFare]:
    """Extrae y ordena en ranking las opciones de vuelo desde SerpApi (google_flights)."""
    raw_groups = [
        ("BEST", payload.get("best_flights") or []),
        ("OTHER", payload.get("other_flights") or []),
    ]
    fares: list[OfferFare] = []
    seen_keys: set[str] = set()
    label = leg_label or ("Ida y vuelta" if trip_type == "round-trip" else "Solo ida (one-way)")

    for group_tag, items in raw_groups:
        for idx, item in enumerate(items):
            price = item.get("price")
            if price is None:
                continue
            legs = item.get("flights") or []
            first_leg = legs[0] if legs else {}
            airline_name = str(first_leg.get("airline") or "Vuelo")
            flight_num = str(first_leg.get("flight_number") or "").strip()
            travel_class = str(first_leg.get("travel_class") or "Economy")
            total_min = item.get("total_duration")
            stops = max(0, len(legs) - 1)

            code_base = flight_num.replace(" ", "_") if flight_num else f"{group_tag}_{idx + 1}"
            fare_code = f"{leg_prefix}_{code_base}_{stops}S".upper()
            if fare_code in seen_keys:
                continue
            seen_keys.add(fare_code)

            benefits: list[str] = [
                f"Tramo: {label}",
                f"Aerolínea: {airline_name}",
                f"Clase: {travel_class}",
                "Vuelo directo" if stops == 0 else f"{stops} escala(s)",
            ]
            if total_min:
                hrs, mins = divmod(int(total_min), 60)
                benefits.append(f"Duración: {hrs}h {mins:02d}m")
            dep = (first_leg.get("departure_airport") or {}).get("time")
            arr = (legs[-1].get("arrival_airport") or {}).get("time") if legs else None
            if dep and arr:
                benefits.append(f"Horario: {dep} → {arr}")

            fares.append(
                OfferFare(
                    fare_code=fare_code,
                    fare_name=f"{airline_name} {flight_num}".strip(),
                    currency=currency,
                    price=float(price),
                    is_recommended=False,
                    benefits=benefits,
                )
            )

    fares.sort(key=lambda f: f.price)
    top_fares = fares[:4]
    for rank, fare in enumerate(top_fares, start=1):
        fare.fare_name = f"#{rank} {fare.fare_name}"
        if rank == 1:
            fare.is_recommended = True
    return top_fares


class FlightDataProvider:
    def is_serpapi_configured(self) -> bool:
        return bool(config.SERPAPI_API_KEY)

    def is_aviationstack_configured(self) -> bool:
        return bool(config.AVIATIONSTACK_API_KEY)

    def fetch_aviationstack_status(self, trip: dict[str, Any]) -> list[dict[str, Any]]:
        """Consulta opcional de estado/horarios de ruta en AviationStack."""
        if not self.is_aviationstack_configured():
            return []
        airline_info = AIRLINES.get(trip.get("airline", "avianca").lower(), {"iata": ""})
        params: dict[str, Any] = {
            "access_key": config.AVIATIONSTACK_API_KEY,
            "dep_iata": trip["origin"].upper(),
            "arr_iata": trip["destination"].upper(),
            "limit": 5,
        }
        if airline_info.get("iata"):
            params["airline_iata"] = airline_info["iata"]
        try:
            with httpx.Client() as client:
                resp = client.get(AVIATIONSTACK_URL, params=params, timeout=15.0)
            if resp.status_code != 200:
                return []
            return resp.json().get("data") or []
        except Exception:
            return []

    def _query_one_way_leg(
        self,
        client: httpx.Client,
        *,
        origin: str,
        destination: str,
        date: str,
        trip: dict[str, Any],
        iata: str,
        leg_prefix: str,
        leg_label: str,
    ) -> list[OfferFare]:
        params: dict[str, Any] = {
            "engine": "google_flights",
            "api_key": config.SERPAPI_API_KEY,
            "departure_id": origin,
            "arrival_id": destination,
            "outbound_date": date,
            "type": 2,  # Solo ida por tramo para obtener precio separado exacto
            "travel_class": SERPAPI_CABIN_MAP.get(trip.get("cabin", "eco").lower(), 1),
            "adults": int(trip.get("adults", 1)),
            "currency": config.SERPAPI_CURRENCY,
            "hl": trip.get("language", "ES").lower(),
            "gl": trip.get("point_of_sale", "CO").lower(),
        }
        if int(trip.get("children", 0)) > 0:
            params["children"] = int(trip["children"])
        if int(trip.get("infants", 0)) > 0:
            params["infants_in_seat"] = int(trip["infants"])
        if iata:
            params["include_airlines"] = iata

        resp = client.get(SERPAPI_URL, params=params, timeout=30.0)
        if resp.status_code != 200:
            raise RuntimeError(f"SerpApi HTTP {resp.status_code}: {resp.text[:250]}")
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"SerpApi: {data['error']}")
        return parse_serpapi_flights(
            data,
            currency=config.SERPAPI_CURRENCY,
            trip_type=trip.get("trip_type", "round-trip"),
            leg_prefix=leg_prefix,
            leg_label=leg_label,
        )

    def fetch_offers(self, trip: dict[str, Any]) -> FetchResult:
        airline_key = trip.get("airline", "avianca").lower()
        booking_url = build_booking_url(trip)
        start = time.perf_counter()

        if not self.is_serpapi_configured():
            return FetchResult(
                airline=airline_key,
                url=booking_url,
                status="error",
                fares=[],
                duration_ms=0,
                error_message=(
                    "Falta SERPAPI_API_KEY en el archivo .env "
                    "(copia .env.example a .env y pega tu clave de SerpApi)."
                ),
            )

        airline_info = AIRLINES.get(airline_key, {"iata": ""})
        iata = airline_info.get("iata", "")
        trip_type = trip.get("trip_type", "round-trip")
        origin = trip["origin"].upper()
        destination = trip["destination"].upper()

        try:
            with httpx.Client() as client:
                if trip_type == "round-trip" and trip.get("return_date"):
                    outbound_fares = self._query_one_way_leg(
                        client,
                        origin=origin,
                        destination=destination,
                        date=trip["departure_date"],
                        trip=trip,
                        iata=iata,
                        leg_prefix="OUT",
                        leg_label=f"Ida ({origin} → {destination})",
                    )
                    return_fares = self._query_one_way_leg(
                        client,
                        origin=destination,
                        destination=origin,
                        date=trip["return_date"],
                        trip=trip,
                        iata=iata,
                        leg_prefix="RET",
                        leg_label=f"Regreso ({destination} → {origin})",
                    )
                    fares: list[OfferFare] = [*outbound_fares, *return_fares]
                    if outbound_fares and return_fares:
                        best_out = outbound_fares[0]
                        best_ret = return_fares[0]
                        fares.append(
                            OfferFare(
                                fare_code="TOTAL_ROUNDTRIP",
                                fare_name="Suma más barata (Ida + Regreso)",
                                currency=config.SERPAPI_CURRENCY,
                                price=round(best_out.price + best_ret.price, 2),
                                is_recommended=True,
                                benefits=[
                                    f"Ida: {best_out.fare_name} ({best_out.currency} {best_out.price:,.0f})",
                                    f"Regreso: {best_ret.fare_name} ({best_ret.currency} {best_ret.price:,.0f})",
                                ],
                            )
                        )
                else:
                    fares = self._query_one_way_leg(
                        client,
                        origin=origin,
                        destination=destination,
                        date=trip["departure_date"],
                        trip=trip,
                        iata=iata,
                        leg_prefix="OW",
                        leg_label=f"Solo ida ({origin} → {destination})",
                    )

            duration_ms = int((time.perf_counter() - start) * 1000)
            if not fares:
                return FetchResult(
                    airline=airline_key,
                    url=booking_url,
                    status="empty",
                    fares=[],
                    duration_ms=duration_ms,
                    error_message="SerpApi no devolvió vuelos disponibles para esta ruta y fechas.",
                )

            return FetchResult(
                airline=airline_key,
                url=booking_url,
                status="ok",
                fares=fares,
                duration_ms=duration_ms,
            )
        except Exception as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            return FetchResult(
                airline=airline_key,
                url=booking_url,
                status="error",
                fares=[],
                duration_ms=duration_ms,
                error_message=f"{type(exc).__name__}: {exc}",
            )


flight_provider = FlightDataProvider()
