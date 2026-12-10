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

En el módulo de Viajes marca uno o varios viajes y pulsa **Descargar CSV** o **Descargar Excel**. Cada viaje sale en su propio archivo (si eliges varios, llegan juntos en un ZIP) con la configuración, las consultas y todas las tarifas guardadas. En cada tarjeta también están los botones **CSV** y **Excel** para bajar solo ese viaje.

Sin `DATABASE_URL`, todo sigue guardándose en SQLite (`data/aerosense.db`).

---

## Despliegue: Vercel + Render + Supabase

El frontend estático va a **Vercel**, la API de FastAPI a **Render (capa gratuita)** y los datos a **Supabase**. En tu computadora no cambia nada hasta que definas `DATABASE_URL`.

La capa gratuita de Render se duerme tras unos minutos sin visitas. Al despertar, el planificador retoma los viajes que ya cumplieron su intervalo. Para que las consultas de cada 8 horas ocurran solas, el servicio tiene que estar despierto (por ejemplo, un ping externo a `/api/health` cada 10 minutos). Usa **un solo** proceso: más instancias duplicarían las consultas a SerpApi.

### 1. Supabase

1. Crea un proyecto en [Supabase](https://supabase.com/dashboard). La región East US queda cerca de Render en Ohio.
2. En **Connect**, elige **Session pooler** y copia la cadena (puerto **5432**, host `pooler.supabase.com`). Render no alcanza la conexión directa `db.<ref>.supabase.co`, que es IPv6.
3. Sustituye `[YOUR-DATABASE-PASSWORD]`. Si la contraseña tiene `@`, `#`, `?` o espacios, codifícalos (`@` pasa a `%40`).
4. Al arrancar, la API crea las tablas, los índices y deja RLS activo sin permisos para `anon` ni `authenticated`. El archivo está en `supabase/migrations/20261209200000_aerosense_init.sql` por si quieres pegarlo también en el SQL Editor.
5. Para llevar los viajes que ya tienes en SQLite:

```powershell
python scripts/import_sqlite_to_supabase.py
```

Ese comando no borra `data/aerosense.db`. Si Supabase ya tiene viajes, no pisa nada salvo que agregues `--replace`.

### 2. Render (API)

Cuando `render.yaml` esté en GitHub, abre:

https://dashboard.render.com/blueprint/new?repo=https://github.com/eascendra/AeroSense

Completa los secretos que el blueprint deja en blanco:

| Variable | Valor |
| --- | --- |
| `DATABASE_URL` | Cadena Session pooler de Supabase |
| `SERPAPI_API_KEY` | Tu clave de SerpApi |
| `AVIATIONSTACK_API_KEY` | Opcional |
| `CORS_ORIGINS` | La URL exacta de Vercel, por ejemplo `https://aerosense.vercel.app` |
| `ADMIN_PASSWORD` | Contraseña larga. Sin ella el servicio no arranca |

`ADMIN_PASSWORD` no va en Vercel. Quien abre la página puede ver y descargar viajes; para crearlos, pausarlos, eliminarlos o pulsar **Consultar ahora** tiene que entrar con esa contraseña. El navegador guarda una cookie que el JavaScript no puede leer. `CORS_ORIGINS` tiene que ser la URL exacta del frontend: con `*` el navegador no acepta esa cookie entre Vercel y Render. Si abres la propia URL de Render, la pantalla y la API son el mismo sitio y la sesión funciona igual.

En tu computadora, deja `ADMIN_PASSWORD` sin definir y la app local sigue sin pedir clave. Si la defines en `.env`, verás el mismo inicio de sesión.

La API queda en `https://aerosense-api.onrender.com` (el nombre puede variar). Comprueba `https://<tu-servicio>.onrender.com/api/health`: `database_backend` debe decir `supabase`.

### 3. Vercel (frontend)

1. Importa el mismo repositorio en [Vercel](https://vercel.com/new).
2. Framework: **Other**. El build es `node scripts/build_frontend.mjs` y publica `frontend-dist` (ya está en `vercel.json`).
3. Variable de entorno `AEROSENSE_API_BASE` = la URL pública de Render, sin barra final.
4. Deploy. Luego pon esa URL de Vercel en `CORS_ORIGINS` de Render y vuelve a desplegar el frontend si cambias la variable.

---

## Pruebas

```powershell
python -m pytest -v
```
