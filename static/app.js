const API_BASE = String(window.AEROSENSE_API_BASE || "").replace(/\/$/, "");

const state = {
  trips: [],
  activeTab: "viajes",
  selectedTripId: null,
  selectedFareCode: null,
  selectedExportIds: new Set(),
  authRequired: false,
  authenticated: true,
  chart: null,
};

const $ = (sel) => document.querySelector(sel);

function showToast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => el.classList.add("hidden"), 3500);
}

function formatMoney(value, currency = "COP") {
  if (value == null || Number.isNaN(Number(value))) return "—";
  return `${currency} ${Number(value).toLocaleString("es-CO", { maximumFractionDigits: 0 })}`;
}

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("es-CO", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function writesLocked() {
  return state.authRequired && !state.authenticated;
}

function guardWrite() {
  if (!writesLocked()) return false;
  renderAuth();
  showToast("Inicia sesión para crear viajes o consultar tarifas.");
  const input = document.querySelector("#loginForm input[name='password']");
  if (input) input.focus();
  return true;
}

function renderAuth() {
  const form = $("#loginForm");
  const logout = $("#btnLogout");
  if (form) form.classList.toggle("hidden", !(state.authRequired && !state.authenticated));
  if (logout) logout.classList.toggle("hidden", !(state.authRequired && state.authenticated));
}

async function api(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (res.status === 401) {
    state.authenticated = false;
    renderAuth();
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Error en la solicitud");
  }
  return res.json();
}

async function loadSession() {
  try {
    const data = await api("/api/auth/session");
    state.authRequired = !!data.required;
    state.authenticated = !!data.authenticated;
  } catch {
    state.authRequired = false;
    state.authenticated = true;
  }
  renderAuth();
}

async function loadHealth() {
  try {
    const data = await api("/api/health");
    const status = $("#schedulerStatus");
    if (!data.serpapi_configured) {
      status.innerHTML = `<span class="dot" style="background:#d97706"></span><span>Falta SERPAPI_API_KEY en .env</span>`;
    } else {
      status.innerHTML = `<span class="dot"></span><span>Cuota mes: ${data.monthly_requests_used}/${data.monthly_request_budget} req · cada 8h</span>`;
    }
  } catch {
    $("#schedulerStatus").innerHTML = `<span class="dot" style="background:#dc2626"></span><span>Sin conexión</span>`;
  }
}

async function loadTrips() {
  const data = await api("/api/trips");
  state.trips = data.trips || [];
  renderTrips();
  syncForecastTripSelect();
}

function renderFareCard(f, searchUrl) {
  const cls = f.is_recommended ? "recommended" : "";
  return `
    <div class="fare-card ${cls}">
      <div>
        <div class="fare-top">
          <span class="fare-name">${f.fare_name}</span>
          ${f.is_recommended ? '<span class="ribbon">Mejor precio</span>' : ""}
        </div>
        <div class="fare-price">${formatMoney(f.price, f.currency)}</div>
      </div>
      <ul class="fare-benefits">
        ${(f.benefits || []).map((b) => `<li>${b}</li>`).join("")}
      </ul>
      <a class="btn btn-ghost" style="text-align:center;text-decoration:none;margin-top:6px;" href="${searchUrl}" target="_blank" rel="noopener">Abrir página con estos datos ↗</a>
    </div>
  `;
}

function updateExportBar() {
  const count = state.selectedExportIds.size;
  const label = $("#selectedCount");
  if (label) label.textContent = count === 1 ? "1 seleccionado" : `${count} seleccionados`;
  const all = $("#selectAllTrips");
  if (!all) return;
  const every = state.trips.length > 0 && state.trips.every((t) => state.selectedExportIds.has(t.id));
  all.checked = every;
  all.indeterminate = count > 0 && !every;
}

function renderTrips() {
  const alive = new Set(state.trips.map((t) => t.id));
  for (const id of [...state.selectedExportIds]) {
    if (!alive.has(id)) state.selectedExportIds.delete(id);
  }
  const container = $("#tripsList");
  if (!state.trips.length) {
    container.innerHTML = `<div class="card muted">No hay viajes configurados. Crea uno con "+ Nuevo viaje".</div>`;
    updateExportBar();
    return;
  }

  container.innerHTML = state.trips
    .map((t) => {
      const fares = t.latest_fares || [];
      const outFares = fares.filter((f) => f.fare_code.startsWith("OUT_"));
      const retFares = fares.filter((f) => f.fare_code.startsWith("RET_"));
      const totalFare = fares.find((f) => f.fare_code === "TOTAL_ROUNDTRIP");

      let faresHtml = "";
      if (outFares.length || retFares.length) {
        const bestOut = outFares[0];
        const bestRet = retFares[0];
        const sumVal = totalFare
          ? totalFare.price
          : (bestOut?.price || 0) + (bestRet?.price || 0);
        const cur = totalFare?.currency || bestOut?.currency || bestRet?.currency || "COP";
        const summaryHtml =
          bestOut && bestRet
            ? `<div class="roundtrip-summary">
                <div>
                  <div style="font-weight:700;">Suma más barata (Ida + Regreso)</div>
                  <div class="muted">Ida: ${formatMoney(bestOut.price, cur)} + Regreso: ${formatMoney(bestRet.price, cur)}</div>
                </div>
                <div class="roundtrip-total">${formatMoney(sumVal, cur)}</div>
              </div>`
            : "";

        faresHtml = `
          ${summaryHtml}
          <div class="roundtrip-columns">
            <div class="leg-column">
              <div class="leg-title">Vuelo de Ida · ${t.origin} → ${t.destination} (${t.departure_date})</div>
              ${outFares.length ? outFares.map((f) => renderFareCard(f, t.search_url)).join("") : '<p class="muted">Sin vuelos de ida.</p>'}
            </div>
            <div class="leg-column">
              <div class="leg-title">Vuelo de Regreso · ${t.destination} → ${t.origin} (${t.return_date || ""})</div>
              ${retFares.length ? retFares.map((f) => renderFareCard(f, t.search_url)).join("") : '<p class="muted">Sin vuelos de regreso.</p>'}
            </div>
          </div>
        `;
      } else if (fares.length) {
        faresHtml = `<div class="fares-grid">${fares.map((f) => renderFareCard(f, t.search_url)).join("")}</div>`;
      } else {
        faresHtml = `<p class="muted" style="margin-top:14px;">Aún no hay tarifas guardadas. Haz clic en <strong>Consultar ahora</strong> o espera el ciclo automático de ${t.interval_minutes} min.</p>`;
      }

      const lastRun = t.last_run;
      const changeLabel = lastRun
        ? lastRun.changed
          ? " · Precio cambió (guardado)"
          : " · Sin cambios"
        : "";
      const runHtml = lastRun
        ? `<div class="run-status ${lastRun.status === "error" ? "error" : ""}">
            <span><strong>Última consulta:</strong> ${formatTime(lastRun.scraped_at)} · Estado: ${lastRun.status} (${lastRun.fares_count} tarifas en ${(lastRun.duration_ms / 1000).toFixed(1)}s)${changeLabel}</span>
            ${lastRun.error_message ? `<span>${lastRun.error_message}</span>` : ""}
          </div>`
        : "";

      return `
        <article class="card">
          <div class="trip-header">
            <div>
              <div class="route-title">
                <label class="inline-check trip-pick">
                  <input type="checkbox" aria-label="Seleccionar ${t.origin} ${t.destination}" ${state.selectedExportIds.has(t.id) ? "checked" : ""} onchange="toggleExportSelection(${t.id}, this.checked)" />
                </label>
                <span>${t.origin} → ${t.destination}</span>
                <span class="badge badge-avianca">${t.airline}</span>
                <span class="badge ${t.active ? "badge-active" : "badge-paused"}">${t.active ? "Activo" : "Pausado"}</span>
              </div>
              <div class="trip-meta">
                <span>Salida: <strong>${t.departure_date}</strong></span>
                ${t.return_date ? `<span>Regreso: <strong>${t.return_date}</strong></span>` : ""}
                <span>Cabina: <strong>${t.cabin}</strong></span>
                <span>Adultos: <strong>${t.adults}</strong></span>
                <span>POS: <strong>${t.point_of_sale}</strong></span>
                <span>Cada <strong>${t.interval_minutes} min</strong></span>
                <a href="${t.search_url}" target="_blank" rel="noopener">Abrir página ↗</a>
              </div>
            </div>
            <div class="trip-actions">
              <button class="btn btn-primary" onclick="scrapeNow(${t.id}, this)">Consultar ahora</button>
              <button class="btn btn-ghost" onclick="toggleTrip(${t.id}, ${!t.active})">${t.active ? "Pausar" : "Activar"}</button>
              <button class="btn btn-ghost" onclick="openForecastFor(${t.id})">Ver predicción</button>
              <button class="btn btn-ghost" onclick="downloadTrip(${t.id}, 'csv', this)">CSV</button>
              <button class="btn btn-ghost" onclick="downloadTrip(${t.id}, 'xlsx', this)">Excel</button>
              <button class="btn btn-ghost" onclick="deleteTrip(${t.id})">Eliminar</button>
            </div>
          </div>
          ${faresHtml}
          ${runHtml}
        </article>
      `;
    })
    .join("");
  updateExportBar();
}

window.scrapeNow = async (tripId, btn) => {
  if (guardWrite()) return;
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Consultando…";
  try {
    const res = await api(`/api/trips/${tripId}/scrape`, { method: "POST" });
    if (res.status === "ok") {
      showToast(
        res.changed
          ? `Cambio detectado: ${res.fares_count} tarifas guardadas.`
          : `Consulta OK (${res.fares_count} tarifas). Sin cambios respecto al último precio guardado.`
      );
    } else {
      showToast(`Consulta finalizada (${res.status}): ${res.error_message || "sin tarifas"}`);
    }
    await loadTrips();
    if (state.activeTab === "prediccion") await loadForecast();
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
};

window.toggleTrip = async (tripId, active) => {
  if (guardWrite()) return;
  await api(`/api/trips/${tripId}`, {
    method: "PATCH",
    body: JSON.stringify({ active }),
  });
  showToast(active ? "Monitoreo activado." : "Monitoreo pausado.");
  await loadTrips();
};

window.toggleExportSelection = (tripId, checked) => {
  if (checked) state.selectedExportIds.add(tripId);
  else state.selectedExportIds.delete(tripId);
  updateExportBar();
};

window.downloadTrip = (tripId, format, btn) => downloadTrips([tripId], format, btn);

async function downloadTrips(ids, format, btn) {
  if (!ids.length) {
    showToast("Selecciona al menos un viaje.");
    return;
  }
  const original = btn ? btn.textContent : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Descargando…";
  }
  try {
    const res = await fetch(`${API_BASE}/api/export?trip_ids=${ids.join(",")}&format=${encodeURIComponent(format)}`, {
      credentials: "include",
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }));
      const detail = typeof err.detail === "string" ? err.detail : "No se pudo descargar";
      throw new Error(detail);
    }
    const blob = await res.blob();
    const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
    const filename = match
      ? match[1]
      : ids.length > 1
        ? "AeroSense_viajes.zip"
        : `AeroSense_viaje.${format === "xlsx" ? "xlsx" : "csv"}`;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(link.href);
    showToast(
      ids.length === 1
        ? "Descarga lista. El archivo trae la configuración, las consultas y las tarifas de ese viaje."
        : `Descarga lista: ${ids.length} archivos, uno por viaje.`
    );
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = original;
    }
  }
}

window.deleteTrip = async (tripId) => {
  if (guardWrite()) return;
  if (!confirm("¿Eliminar este viaje y su historial local?")) return;
  await api(`/api/trips/${tripId}`, { method: "DELETE" });
  showToast("Viaje eliminado.");
  await loadTrips();
};

window.openForecastFor = (tripId) => {
  state.selectedTripId = tripId;
  switchTab("prediccion");
};

function syncForecastTripSelect() {
  const select = $("#forecastTripSelect");
  if (!state.trips.length) {
    select.innerHTML = `<option value="">Sin viajes</option>`;
    return;
  }
  if (!state.selectedTripId || !state.trips.some((t) => t.id === Number(state.selectedTripId))) {
    state.selectedTripId = state.trips[0].id;
  }
  select.innerHTML = state.trips
    .map(
      (t) =>
        `<option value="${t.id}" ${t.id === Number(state.selectedTripId) ? "selected" : ""}>${t.airline.toUpperCase()} · ${t.origin} → ${t.destination} (${t.departure_date})</option>`
    )
    .join("");
}

async function loadForecast() {
  if (!state.selectedTripId) return;
  const horizon = Number($("#forecastHorizonSelect").value || 12);
  const fareParam = state.selectedFareCode ? `&fare_code=${encodeURIComponent(state.selectedFareCode)}` : "";
  const data = await api(`/api/trips/${state.selectedTripId}/forecast?horizon_steps=${horizon}${fareParam}`);

  const fareSelect = $("#forecastFareSelect");
  const fares = data.available_fares || [];
  state.selectedFareCode = data.selected_fare;
  fareSelect.innerHTML = fares.length
    ? fares.map((c) => `<option value="${c}" ${c === state.selectedFareCode ? "selected" : ""}>${c}</option>`).join("")
    : `<option value="">Sin datos aún</option>`;

  renderForecastKpis(data.forecast);
  renderForecastChart(data);
}

function renderForecastKpis(fc) {
  const container = $("#forecastKpis");
  if (!fc || !fc.summary) {
    container.innerHTML = `<div class="card muted" style="grid-column:1/-1;">Ejecuta al menos un scraping en el módulo de Viajes para ver la serie temporal y su predicción.</div>`;
    return;
  }
  const s = fc.summary;
  const currency = fc.currency || "COP";
  const sign = s.expected_change_pct > 0 ? "+" : "";
  container.innerHTML = `
    <div class="kpi">
      <div class="kpi-label">Precio actual</div>
      <div class="kpi-value">${formatMoney(s.current_price, currency)}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Pronóstico final</div>
      <div class="kpi-value">${formatMoney(s.predicted_end_price, currency)}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Variación esperada</div>
      <div class="kpi-value">${sign}${s.expected_change_pct}% (${s.trend_direction})</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Mínimo / Máximo</div>
      <div class="kpi-value" style="font-size:1rem;">${formatMoney(s.min_price, currency)} / ${formatMoney(s.max_price, currency)}</div>
    </div>
    <div class="kpi">
      <div class="kpi-label">Observaciones</div>
      <div class="kpi-value">${fc.points_count}</div>
    </div>
  `;
}

function renderForecastChart(data) {
  const ctx = $("#forecastChart").getContext("2d");
  const fc = data.forecast;
  const currency = fc.currency || "COP";

  $("#chartTitle").textContent = `${data.trip.origin} → ${data.trip.destination} · Tarifa ${data.selected_fare || "—"}`;
  $("#chartMeta").textContent = `Método: Holt Linear Trend · ${fc.points_count} puntos históricos`;

  const histLabels = (fc.history || []).map((p) => formatTime(p.timestamp));
  const fcLabels = (fc.forecast || []).map((p) => formatTime(p.timestamp));
  const labels = [...histLabels, ...fcLabels];

  const histData = [...(fc.history || []).map((p) => p.price), ...fcLabels.map(() => null)];
  const padCount = Math.max(0, histLabels.length - 1);
  const lastHist = fc.history?.length ? fc.history[fc.history.length - 1].price : null;

  const predData = [
    ...Array(padCount).fill(null),
    ...(lastHist != null ? [lastHist] : []),
    ...(fc.forecast || []).map((p) => p.predicted),
  ];
  const upperData = [
    ...Array(padCount).fill(null),
    ...(lastHist != null ? [lastHist] : []),
    ...(fc.forecast || []).map((p) => p.upper),
  ];
  const lowerData = [
    ...Array(padCount).fill(null),
    ...(lastHist != null ? [lastHist] : []),
    ...(fc.forecast || []).map((p) => p.lower),
  ];

  if (state.chart) state.chart.destroy();

  state.chart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: `Histórico (${data.selected_fare || ""})`,
          data: histData,
          borderColor: "#d90429",
          backgroundColor: "rgba(217, 4, 41, 0.12)",
          borderWidth: 2.5,
          pointRadius: 4,
          tension: 0.2,
        },
        {
          label: "Pronóstico",
          data: predData,
          borderColor: "#2563eb",
          borderDash: [6, 4],
          borderWidth: 2.5,
          pointRadius: 3,
          tension: 0.25,
        },
        {
          label: "Límite superior (95%)",
          data: upperData,
          borderColor: "rgba(37, 99, 235, 0.25)",
          backgroundColor: "rgba(37, 99, 235, 0.08)",
          borderWidth: 1,
          pointRadius: 0,
          fill: "+1",
          tension: 0.25,
        },
        {
          label: "Límite inferior (95%)",
          data: lowerData,
          borderColor: "rgba(37, 99, 235, 0.25)",
          borderWidth: 1,
          pointRadius: 0,
          fill: false,
          tension: 0.25,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        y: {
          ticks: {
            callback: (v) => formatMoney(v, currency),
          },
        },
      },
      plugins: {
        tooltip: {
          callbacks: {
            label: (ctxItem) => `${ctxItem.dataset.label}: ${formatMoney(ctxItem.parsed.y, currency)}`,
          },
        },
      },
    },
  });
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".tab").forEach((el) => {
    const isTarget = el.dataset.tab === tab;
    el.classList.toggle("active", isTarget);
    el.setAttribute("aria-selected", String(isTarget));
  });
  document.querySelectorAll(".panel").forEach((el) => {
    el.classList.toggle("active", el.id === `panel-${tab}`);
  });
  if (tab === "prediccion") {
    syncForecastTripSelect();
    loadForecast();
  }
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

$("#btnToggleForm").addEventListener("click", () => {
  $("#tripForm").classList.toggle("hidden");
});

$("#btnCancelForm").addEventListener("click", () => {
  $("#tripForm").classList.add("hidden");
});

const tripTypeSelect = document.querySelector("#tripForm select[name='trip_type']");
const returnDateInput = document.querySelector("#tripForm input[name='return_date']");
if (tripTypeSelect && returnDateInput) {
  const syncReturnDate = () => {
    const isOneWay = tripTypeSelect.value === "one-way";
    returnDateInput.disabled = isOneWay;
    if (isOneWay) returnDateInput.value = "";
  };
  tripTypeSelect.addEventListener("change", syncReturnDate);
  syncReturnDate();
}

$("#tripForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (guardWrite()) return;
  const fd = new FormData(e.target);
  const payload = {
    airline: fd.get("airline"),
    origin: fd.get("origin").toUpperCase(),
    destination: fd.get("destination").toUpperCase(),
    trip_type: fd.get("trip_type"),
    departure_date: fd.get("departure_date"),
    return_date: fd.get("trip_type") === "round-trip" ? fd.get("return_date") || null : null,
    adults: Number(fd.get("adults")),
    cabin: fd.get("cabin"),
    point_of_sale: fd.get("point_of_sale").toUpperCase(),
    interval_minutes: Number(fd.get("interval_minutes")),
  };
  try {
    await api("/api/trips", { method: "POST", body: JSON.stringify(payload) });
    $("#tripForm").classList.add("hidden");
    showToast("Viaje guardado correctamente.");
    await loadTrips();
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
});

$("#forecastTripSelect").addEventListener("change", (e) => {
  state.selectedTripId = Number(e.target.value);
  state.selectedFareCode = null;
  loadForecast();
});

$("#forecastFareSelect").addEventListener("change", (e) => {
  state.selectedFareCode = e.target.value;
  loadForecast();
});

$("#forecastHorizonSelect").addEventListener("change", () => loadForecast());
$("#btnRefreshForecast").addEventListener("click", () => loadForecast());

$("#selectAllTrips").addEventListener("change", (event) => {
  if (event.target.checked) state.trips.forEach((t) => state.selectedExportIds.add(t.id));
  else state.trips.forEach((t) => state.selectedExportIds.delete(t.id));
  renderTrips();
});

$("#btnExportCsv").addEventListener("click", (event) => {
  downloadTrips([...state.selectedExportIds], "csv", event.currentTarget);
});

$("#btnExportXlsx").addEventListener("click", (event) => {
  downloadTrips([...state.selectedExportIds], "xlsx", event.currentTarget);
});

$("#loginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = new FormData(event.target).get("password");
  try {
    const data = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ password }),
    });
    state.authRequired = !!data.required;
    state.authenticated = !!data.authenticated;
    event.target.reset();
    renderAuth();
    showToast(data.required ? "Sesión iniciada." : "Este servidor no pide contraseña.");
  } catch (err) {
    showToast(err.message);
  }
});

$("#btnLogout").addEventListener("click", async () => {
  const data = await api("/api/auth/logout", { method: "POST" });
  state.authRequired = !!data.required;
  state.authenticated = !!data.authenticated;
  renderAuth();
  showToast("Sesión cerrada.");
});

async function init() {
  await loadSession();
  await loadHealth();
  await loadTrips();
  setInterval(() => {
    loadHealth();
    loadTrips();
    if (state.activeTab === "prediccion") loadForecast();
  }, 30000);
}

init();
