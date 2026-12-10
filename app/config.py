"""Configuración local de AeroSense (SerpApi + AviationStack + SQLite)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

DATA_DIR = ROOT_DIR / "data"
DB_PATH = Path(os.environ.get("AEROSENSE_DB_PATH", str(DATA_DIR / "aerosense.db")))

SERPAPI_API_KEY = os.environ.get("SERPAPI_API_KEY", "").strip()
AVIATIONSTACK_API_KEY = os.environ.get("AVIATIONSTACK_API_KEY", "").strip()
SERPAPI_CURRENCY = os.environ.get("SERPAPI_CURRENCY", "COP").strip().upper()

# 3 consultas al día equidistantes = cada 8 horas (480 min) => 90 req / 30 días
DEFAULT_INTERVAL_MINUTES = int(os.environ.get("AEROSENSE_INTERVAL_MINUTES", "480"))
MONTHLY_REQUEST_BUDGET = int(os.environ.get("MONTHLY_REQUEST_BUDGET", "100"))

HOST = os.environ.get("AEROSENSE_HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", os.environ.get("AEROSENSE_PORT", "8000")))

# Vacío = SQLite local. En Render/Supabase es la cadena Session pooler (puerto 5432).
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

# Vacío en local = la app de tu PC sigue abierta. En Render es obligatoria.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "").strip()

_cors_raw = os.environ.get("CORS_ORIGINS", "*").strip() or "*"
CORS_ORIGINS = [origin.strip() for origin in _cors_raw.split(",") if origin.strip()]


def running_on_render() -> bool:
    return os.environ.get("RENDER", "").lower() == "true" or bool(os.environ.get("RENDER_SERVICE_ID"))
