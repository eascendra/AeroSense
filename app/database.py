"""Base de datos de AeroSense: SQLite en local y Supabase Postgres si hay DATABASE_URL."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app import config
from app.config import DB_PATH

logger = logging.getLogger("aerosense.database")

_MIGRATION_PATH = config.ROOT_DIR / "supabase" / "migrations" / "20261209200000_aerosense_init.sql"
_pool: Any = None
_pool_lock = threading.Lock()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_database_url(url: str) -> str:
    """Acepta postgres:// o postgresql:// y exige SSL, que es lo que pide Supabase."""
    cleaned = url.strip()
    if cleaned.startswith("postgres://"):
        cleaned = "postgresql://" + cleaned[len("postgres://") :]
    if "sslmode=" not in cleaned:
        cleaned += ("&" if "?" in cleaned else "?") + "sslmode=require"
    return cleaned


def split_sql(script: str) -> list[str]:
    """Parte un script en sentencias, respetando bloques $$ ... $$."""
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    length = len(script)
    dollar_tag: str | None = None
    while i < length:
        if dollar_tag is None and script.startswith("--", i):
            newline = script.find("\n", i)
            i = length if newline < 0 else newline + 1
            continue
        if script[i] == "$":
            match = re.match(r"\$[A-Za-z0-9_]*\$", script[i:])
            if match:
                token = match.group(0)
                if dollar_tag is None:
                    dollar_tag = token
                elif token == dollar_tag:
                    dollar_tag = None
                buf.append(token)
                i += len(token)
                continue
        if script[i] == ";" and dollar_tag is None:
            statement = "".join(buf).strip()
            if statement:
                statements.append(statement)
            buf = []
            i += 1
            continue
        buf.append(script[i])
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _uses_postgres(db_path: Path) -> bool:
    """Supabase solo reemplaza la base por defecto. Las pruebas siguen en su SQLite."""
    if not config.DATABASE_URL:
        return False
    try:
        return Path(db_path).resolve() == Path(DB_PATH).resolve()
    except OSError:
        return Path(db_path) == Path(DB_PATH)


def _get_pool() -> Any:
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is None:
            from psycopg_pool import ConnectionPool

            logger.info("Abriendo pool de Supabase (máximo 3 conexiones, sin prepared statements).")
            _pool = ConnectionPool(
                conninfo=normalize_database_url(config.DATABASE_URL),
                min_size=0,
                max_size=3,
                timeout=20,
                max_idle=60,
                kwargs={"prepare_threshold": None},
                open=True,
            )
    return _pool


class FlexRow(dict):
    """Fila con acceso por nombre y por índice, igual que sqlite3.Row."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class CursorResult:
    def __init__(self, rows: list[Any], lastrowid: int | None, rowcount: int) -> None:
        self._rows = rows
        self._index = 0
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    def fetchone(self) -> Any:
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self) -> list[Any]:
        rows = self._rows[self._index :]
        self._index = len(self._rows)
        return rows


class PgConn:
    """Conexión Postgres con los mismos métodos que usa el código de SQLite."""

    def __init__(self, raw: Any) -> None:
        self.raw = raw

    def execute(self, sql: str, params: Any = ()) -> CursorResult:
        statement = sql.strip().rstrip(";").strip()
        returning = False
        if statement.upper().startswith("INSERT") and "RETURNING" not in statement.upper():
            statement += " RETURNING id"
            returning = True
        statement = statement.replace("?", "%s")
        with self.raw.cursor() as cur:
            cur.execute(statement, params if params else None)
            lastrowid = None
            rows: list[Any] = []
            if returning:
                record = cur.fetchone()
                if record is not None:
                    lastrowid = int(record["id"] if isinstance(record, dict) else record[0])
            elif cur.description:
                columns = [col.name for col in cur.description]
                for record in cur.fetchall():
                    if isinstance(record, dict):
                        rows.append(FlexRow(record))
                    else:
                        rows.append(FlexRow({name: value for name, value in zip(columns, record)}))
            rowcount = cur.rowcount
        return CursorResult(rows, lastrowid, rowcount)

    def execute_raw(self, sql: str) -> None:
        with self.raw.cursor() as cur:
            cur.execute(sql)

    def execute_many(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        if not rows:
            return
        with self.raw.cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), rows)


@contextmanager
def postgres_connection() -> Iterator[PgConn]:
    if not config.DATABASE_URL:
        raise RuntimeError("Falta DATABASE_URL para conectar con Supabase.")
    from psycopg.rows import dict_row

    pool = _get_pool()
    with pool.connection() as raw:
        raw.row_factory = dict_row
        raw.prepare_threshold = None
        yield PgConn(raw)


def init_postgres_schema() -> None:
    """Crea las tablas en Supabase. Se puede ejecutar varias veces."""
    if not config.DATABASE_URL:
        raise RuntimeError("Falta DATABASE_URL para inicializar Supabase.")
    if not _MIGRATION_PATH.is_file():
        raise RuntimeError(f"No está el esquema de Supabase: {_MIGRATION_PATH}")
    script = _MIGRATION_PATH.read_text(encoding="utf-8")
    try:
        with get_conn() as conn:
            for statement in split_sql(script):
                conn.execute_raw(statement)
    except Exception as exc:
        raise RuntimeError(
            "No se pudo preparar Supabase. En Render, DATABASE_URL debe ser la cadena "
            "Session pooler (host pooler.supabase.com, puerto 5432)."
        ) from exc


def _seed_postgres_if_empty() -> None:
    with get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) FROM trips").fetchone()
        if row and int(row[0]):
            return
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO trips (
                airline, origin, destination, departure_date, return_date,
                trip_type, adults, children, infants, cabin,
                point_of_sale, language, interval_minutes, active,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "avianca",
                "CTG",
                "GRU",
                "2027-02-15",
                "2027-07-20",
                "round-trip",
                1,
                0,
                0,
                "eco",
                "CO",
                "ES",
                480,
                1,
                now,
                now,
            ),
        )


@contextmanager
def get_conn(db_path: Path = DB_PATH) -> Iterator[Any]:
    if _uses_postgres(db_path):
        with postgres_connection() as conn:
            yield conn
        return
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    """Crea tablas y siembra el viaje piloto de Avianca si la base está vacía."""
    if _uses_postgres(db_path):
        init_postgres_schema()
        _seed_postgres_if_empty()
        return
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                airline TEXT NOT NULL DEFAULT 'avianca',
                origin TEXT NOT NULL,
                destination TEXT NOT NULL,
                departure_date TEXT NOT NULL,
                return_date TEXT,
                trip_type TEXT NOT NULL DEFAULT 'round-trip',
                adults INTEGER NOT NULL DEFAULT 1,
                children INTEGER NOT NULL DEFAULT 0,
                infants INTEGER NOT NULL DEFAULT 0,
                cabin TEXT NOT NULL DEFAULT 'eco',
                point_of_sale TEXT NOT NULL DEFAULT 'CO',
                language TEXT NOT NULL DEFAULT 'ES',
                interval_minutes INTEGER NOT NULL DEFAULT 480,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scrape_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
                airline TEXT NOT NULL,
                url TEXT NOT NULL,
                status TEXT NOT NULL,
                filter_active TEXT,
                fares_count INTEGER NOT NULL DEFAULT 0,
                changed INTEGER NOT NULL DEFAULT 0,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                error_message TEXT,
                scraped_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS fare_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL REFERENCES scrape_runs(id) ON DELETE CASCADE,
                trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
                airline TEXT NOT NULL,
                fare_code TEXT NOT NULL,
                fare_name TEXT NOT NULL,
                currency TEXT NOT NULL,
                price REAL NOT NULL,
                is_recommended INTEGER NOT NULL DEFAULT 0,
                benefits_json TEXT NOT NULL DEFAULT '[]',
                scraped_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_runs_trip_time
                ON scrape_runs(trip_id, scraped_at DESC);
            CREATE INDEX IF NOT EXISTS idx_fares_trip_time
                ON fare_snapshots(trip_id, scraped_at ASC);
            """
        )

        # Migración ligera para bases existentes sin columna `changed`
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(scrape_runs)").fetchall()}
        if "changed" not in cols:
            conn.execute("ALTER TABLE scrape_runs ADD COLUMN changed INTEGER NOT NULL DEFAULT 0")

        count = conn.execute("SELECT COUNT(*) FROM trips").fetchone()[0]
        if count == 0:
            now = utc_now_iso()
            conn.execute(
                """
                INSERT INTO trips (
                    airline, origin, destination, departure_date, return_date,
                    trip_type, adults, children, infants, cabin,
                    point_of_sale, language, interval_minutes, active,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "avianca",
                    "CTG",
                    "GRU",
                    "2027-02-15",
                    "2027-07-20",
                    "round-trip",
                    1,
                    0,
                    0,
                    "eco",
                    "CO",
                    "ES",
                    480,
                    1,
                    now,
                    now,
                ),
            )


def _row_to_trip(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["active"] = bool(d["active"])
    return d


def list_trips(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM trips ORDER BY id ASC").fetchall()
        trips = []
        for row in rows:
            trip = _row_to_trip(row)
            last_run = conn.execute(
                """
                SELECT id, status, fares_count, changed, duration_ms, error_message, scraped_at, url
                FROM scrape_runs
                WHERE trip_id = ?
                ORDER BY scraped_at DESC, id DESC
                LIMIT 1
                """,
                (trip["id"],),
            ).fetchone()
            if last_run:
                lr = dict(last_run)
                lr["changed"] = bool(lr["changed"])
                trip["last_run"] = lr
            else:
                trip["last_run"] = None

            # Mostrar siempre las últimas tarifas guardadas (aunque la última consulta no haya tenido cambios)
            latest_saved_run = conn.execute(
                """
                SELECT run_id FROM fare_snapshots
                WHERE trip_id = ?
                ORDER BY scraped_at DESC, id DESC
                LIMIT 1
                """,
                (trip["id"],),
            ).fetchone()
            if latest_saved_run:
                fares = conn.execute(
                    """
                    SELECT fare_code, fare_name, currency, price, is_recommended, benefits_json, scraped_at
                    FROM fare_snapshots
                    WHERE run_id = ?
                    ORDER BY price ASC
                    """,
                    (latest_saved_run["run_id"],),
                ).fetchall()
                trip["latest_fares"] = [
                    {
                        "fare_code": f["fare_code"],
                        "fare_name": f["fare_name"],
                        "currency": f["currency"],
                        "price": f["price"],
                        "is_recommended": bool(f["is_recommended"]),
                        "benefits": json.loads(f["benefits_json"]),
                        "scraped_at": f["scraped_at"],
                    }
                    for f in fares
                ]
            else:
                trip["latest_fares"] = []
            trips.append(trip)
        return trips


def get_trip(trip_id: int, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        return _row_to_trip(row) if row else None


def create_trip(data: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any]:
    now = utc_now_iso()
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO trips (
                airline, origin, destination, departure_date, return_date,
                trip_type, adults, children, infants, cabin,
                point_of_sale, language, interval_minutes, active,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["airline"].lower(),
                data["origin"].upper(),
                data["destination"].upper(),
                data["departure_date"],
                data.get("return_date"),
                data["trip_type"],
                data["adults"],
                data["children"],
                data["infants"],
                data["cabin"],
                data["point_of_sale"].upper(),
                data["language"].upper(),
                data["interval_minutes"],
                1 if data.get("active", True) else 0,
                now,
                now,
            ),
        )
        trip_id = cur.lastrowid
    return get_trip(int(trip_id), db_path)  # type: ignore[return-value]


def update_trip(trip_id: int, updates: dict[str, Any], db_path: Path = DB_PATH) -> dict[str, Any] | None:
    if not updates:
        return get_trip(trip_id, db_path)
    allowed = {
        "origin", "destination", "departure_date", "return_date",
        "trip_type", "adults", "children", "infants", "cabin",
        "point_of_sale", "language", "interval_minutes", "active",
    }
    fields: list[str] = []
    values: list[Any] = []
    for k, v in updates.items():
        if k not in allowed:
            continue
        if k in ("origin", "destination", "point_of_sale", "language") and isinstance(v, str):
            v = v.upper()
        if k == "active":
            v = 1 if v else 0
        fields.append(f"{k} = ?")
        values.append(v)
    if not fields:
        return get_trip(trip_id, db_path)
    fields.append("updated_at = ?")
    values.append(utc_now_iso())
    values.append(trip_id)
    with get_conn(db_path) as conn:
        conn.execute(f"UPDATE trips SET {', '.join(fields)} WHERE id = ?", values)
    return get_trip(trip_id, db_path)


def delete_trip(trip_id: int, db_path: Path = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))
        return cur.rowcount > 0


def _latest_fare_signature(conn: sqlite3.Connection, trip_id: int) -> dict[str, tuple[str, float]]:
    row = conn.execute(
        """
        SELECT run_id FROM fare_snapshots
        WHERE trip_id = ?
        ORDER BY scraped_at DESC, id DESC
        LIMIT 1
        """,
        (trip_id,),
    ).fetchone()
    if not row:
        return {}
    rows = conn.execute(
        "SELECT fare_code, currency, price FROM fare_snapshots WHERE run_id = ?",
        (row["run_id"],),
    ).fetchall()
    return {str(r["fare_code"]).upper(): (str(r["currency"]), round(float(r["price"]), 2)) for r in rows}


def save_scrape_result(
    trip_id: int,
    airline: str,
    url: str,
    status: str,
    filter_active: str | None,
    duration_ms: int,
    fares: list[dict[str, Any]],
    error_message: str | None = None,
    scraped_at: str | None = None,
    only_if_changed: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Registra la consulta y guarda nuevos snapshots solo si los precios cambiaron."""
    ts = scraped_at or utc_now_iso()
    new_sig = {
        str(f["fare_code"]).upper(): (str(f["currency"]), round(float(f["price"]), 2))
        for f in fares
    }
    with get_conn(db_path) as conn:
        prev_sig = _latest_fare_signature(conn, trip_id)
        has_changed = bool(fares) and (not only_if_changed or new_sig != prev_sig)

        cur = conn.execute(
            """
            INSERT INTO scrape_runs (
                trip_id, airline, url, status, filter_active,
                fares_count, changed, duration_ms, error_message, scraped_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trip_id,
                airline,
                url,
                status,
                filter_active,
                len(fares),
                1 if has_changed else 0,
                duration_ms,
                error_message,
                ts,
            ),
        )
        run_id = int(cur.lastrowid)
        if has_changed:
            for fare in fares:
                conn.execute(
                    """
                    INSERT INTO fare_snapshots (
                        run_id, trip_id, airline, fare_code, fare_name,
                        currency, price, is_recommended, benefits_json, scraped_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        trip_id,
                        airline,
                        fare["fare_code"],
                        fare["fare_name"],
                        fare["currency"],
                        float(fare["price"]),
                        1 if fare.get("is_recommended") else 0,
                        json.dumps(fare.get("benefits", []), ensure_ascii=False),
                        ts,
                    ),
                )
    return {
        "run_id": run_id,
        "trip_id": trip_id,
        "status": status,
        "fares_count": len(fares),
        "changed": has_changed,
        "duration_ms": duration_ms,
        "error_message": error_message,
        "scraped_at": ts,
    }


def list_scrape_runs(trip_id: int, limit: int = 30, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM scrape_runs
            WHERE trip_id = ?
            ORDER BY scraped_at DESC, id DESC
            LIMIT ?
            """,
            (trip_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def count_monthly_requests(db_path: Path = DB_PATH) -> int:
    """Cuenta las consultas ejecutadas en los últimos 30 días para cuidar la cuota de 100 req."""
    month_prefix = datetime.now(timezone.utc).strftime("%Y-%m-")
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM scrape_runs WHERE scraped_at LIKE ?",
            (f"{month_prefix}%",),
        ).fetchone()
        return int(row[0]) if row else 0


def get_fare_history(
    trip_id: int,
    fare_code: str | None = None,
    limit: int = 500,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        if fare_code:
            rows = conn.execute(
                """
                SELECT id, run_id, fare_code, fare_name, currency, price, is_recommended, benefits_json, scraped_at
                FROM fare_snapshots
                WHERE trip_id = ? AND UPPER(fare_code) = UPPER(?)
                ORDER BY scraped_at ASC, id ASC
                LIMIT ?
                """,
                (trip_id, fare_code, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, run_id, fare_code, fare_name, currency, price, is_recommended, benefits_json, scraped_at
                FROM fare_snapshots
                WHERE trip_id = ?
                ORDER BY scraped_at ASC, id ASC
                LIMIT ?
                """,
                (trip_id, limit),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "run_id": r["run_id"],
                "fare_code": r["fare_code"],
                "fare_name": r["fare_name"],
                "currency": r["currency"],
                "price": r["price"],
                "is_recommended": bool(r["is_recommended"]),
                "benefits": json.loads(r["benefits_json"]),
                "scraped_at": r["scraped_at"],
            }
            for r in rows
        ]
