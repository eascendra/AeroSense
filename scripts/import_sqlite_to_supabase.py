"""Copia la base SQLite local a Supabase sin borrar el archivo local.

Uso (con DATABASE_URL de la cadena Session pooler en .env):

    python scripts/import_sqlite_to_supabase.py
    python scripts/import_sqlite_to_supabase.py --replace
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database  # noqa: E402

TABLES = ("trips", "scrape_runs", "fare_snapshots")


def main() -> None:
    parser = argparse.ArgumentParser(description="Copia AeroSense SQLite hacia Supabase.")
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Borra los viajes que ya existan en Supabase y vuelve a copiar SQLite.",
    )
    parser.add_argument("--sqlite", type=Path, default=config.DB_PATH, help="Ruta del archivo SQLite.")
    args = parser.parse_args()

    if not config.DATABASE_URL:
        sys.exit("Falta DATABASE_URL. Pega la cadena Session pooler de Supabase en .env.")
    source = args.sqlite
    if not source.is_file():
        sys.exit(f"No existe la base SQLite: {source}")

    database.init_postgres_schema()
    with sqlite3.connect(source) as src, database.postgres_connection() as dest:
        src.row_factory = sqlite3.Row
        existing = dest.execute("SELECT COUNT(*) FROM trips").fetchone()
        count = int(existing[0]) if existing else 0
        if count and not args.replace:
            sys.exit(
                f"Supabase ya tiene {count} viaje(s). "
                "No copié nada. Vuelve a ejecutar con --replace si quieres reemplazarlos."
            )
        if args.replace:
            dest.execute("TRUNCATE TABLE trips RESTART IDENTITY CASCADE")

        for table in TABLES:
            rows = src.execute(f"SELECT * FROM {table} ORDER BY id ASC").fetchall()
            if not rows:
                continue
            columns = rows[0].keys()
            column_list = ", ".join(columns)
            placeholders = ", ".join(["%s"] * len(columns))
            payload = [tuple(row[column] for column in columns) for row in rows]
            dest.execute_many(
                f"INSERT INTO {table} ({column_list}) VALUES ({placeholders})",
                payload,
            )
            dest.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"GREATEST(COALESCE((SELECT MAX(id) FROM {table}), 1), 1), true)"
            )
            print(f"{table}: {len(rows)} fila(s)")

    print("Copia terminada. El archivo SQLite local no se modificó.")


if __name__ == "__main__":
    main()
