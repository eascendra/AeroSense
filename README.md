# AeroSense

Plataforma local para monitorear tarifas aéreas **3 veces al día de forma equidistante (cada 8 horas)** con **SerpApi (Google Flights)** y **AviationStack**, cuidando tu presupuesto de **100 requests/mes** (3 req/día × 30 días = 90 req/mes).

- **Aerolíneas soportadas:** Avianca (`AV`), KLM (`KL`) o todas las aerolíneas.
- **Guardado inteligente en tiempo real:** consulta cada 8 horas (480 min) o manualmente y guarda nuevos snapshots en **SQLite** (`data/aerosense.db`) únicamente cuando el precio cambia.
- **Control de cuota mensual:** muestra en la barra superior `Cuota mes: X/100 req` y detiene automáticamente las consultas programadas si se alcanza el límite mensual.
- **Enlace directo a la página:** cada viaje y tarjeta de tarifa incluye un botón **Abrir página con estos datos ↗** (Avianca, KLM o Google Flights).
- **Dos módulos:**
  1. **Viajes:** rutas, consultas a SerpApi, detección de cambios y enlace directo a la aerolínea.
  2. **Predicción:** gráfica interactiva (Chart.js) con histórico de cambios y pronóstico **Holt Linear Trend** (3, 7, 15 o 30 días con banda de confianza al 95%).

---

## Configuración rápida (3 pasos)

1. Copia `.env.example` a `.env` y agrega tu clave de SerpApi (y opcionalmente AviationStack):

```powershell
Copy-Item .env.example .env
```

```env
SERPAPI_API_KEY=tu_serpapi_key
AVIATIONSTACK_API_KEY=tu_aviationstack_key
SERPAPI_CURRENCY=COP
MONTHLY_REQUEST_BUDGET=100
AEROSENSE_INTERVAL_MINUTES=480
```

2. Instala dependencias y arranca el servidor local:

```powershell
python -m pip install -r requirements.txt
python run.py
```

3. Abre **http://localhost:8000** (API Docs en **http://localhost:8000/docs**).

---

## Pruebas

```powershell
python -m pytest -v
```
