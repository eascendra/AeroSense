"""Lanzador local de AeroSense (SerpApi + AviationStack + SQLite)."""

from __future__ import annotations

import uvicorn

from app.config import HOST, MONTHLY_REQUEST_BUDGET, PORT, SERPAPI_API_KEY

if __name__ == "__main__":
    print("=" * 62)
    print(f"  AeroSense — SerpApi + AviationStack (3x/día = cada 8h)")
    print(f"  Presupuesto mensual: {MONTHLY_REQUEST_BUDGET} requests")
    print(f"  Dashboard: http://localhost:{PORT}")
    print(f"  API Docs:  http://localhost:{PORT}/docs")
    if not SERPAPI_API_KEY:
        print("  AVISO: Falta .env con SERPAPI_API_KEY (ver .env.example)")
    print("=" * 62)
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=False)
