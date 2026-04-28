function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

async function cargarVistaEficiencia() {
  const MSJ_RANGO_FECHAS_INVALIDO =
    "Rango de fechas no válido: la fecha «Hasta» debe ser igual o posterior a «Desde».";

  function validarRangoFechasUI() {
    const d = document.getElementById("fechaDesde")?.value?.trim();
    const h = document.getElementById("fechaHasta")?.value?.trim();
    if (d && h && d > h) throw new Error(MSJ_RANGO_FECHAS_INVALIDO);
  }

  function periodoQueryString() {
    const p = new URLSearchParams();
    const d = document.getElementById("fechaDesde")?.value?.trim();
    const h = document.getElementById("fechaHasta")?.value?.trim();
    if (d) p.set("fecha_desde", d);
    if (h) p.set("fecha_hasta", h);
    const s = p.toString();
    return s ? `?${s}` : "";
  }

  async function fetchJson(url) {
    const r = await fetch(url, { credentials: "same-origin" });
    let body = null;
    try {
      body = await r.json();
    } catch (_e) {
      body = null;
    }
    if (!r.ok) {
      const msg = (body && (body.detail || body.error)) || `Error ${r.status} al cargar ${url}`;
      throw new Error(msg);
    }
    return body;
  }

  let personal, eficiencia;
  try {
    validarRangoFechasUI();
    const qs = periodoQueryString();
    [personal, eficiencia] = await Promise.all([fetchJson(`/api/personal/por-empresa/${qs}`), fetchJson(`/api/eficiencia/${qs}`)]);
  } catch (e) {
    alert(e?.message || "No se pudo cargar eficiencia");
    return;
  }

  setText("kpi-personal", personal.total_trabajadores ?? "—");
  const ap = personal.agregados_por_tipo || {};
  setText(
    "kpi-personal-desglose",
    `Operadora: ${ap.OPERADORA || 0} · Subcontratista: ${ap.SUBCONTRATISTA || 0} · Operativo: ${ap.OPERATIVO || 0} · Interventoría: ${ap.INTERVENTORIA || 0}`
  );

  const kpis = eficiencia.kpis || {};
  setText("kpi-avisos-trabajador", kpis.avisos_atendidos_por_trabajador !== undefined ? Number(kpis.avisos_atendidos_por_trabajador).toFixed(2) : "—");
  setText("kpi-ocupacion-m2", kpis.ocupacion_ponderada_por_m2 !== undefined ? Number(kpis.ocupacion_ponderada_por_m2).toFixed(4) : "—");
  setText("kpi-m2-total", kpis.m2_total_pma !== undefined ? Number(kpis.m2_total_pma).toFixed(2) : "—");

  const items = personal.items || [];
  const canvas = document.getElementById("chart-personal");
  if (!canvas) return;
  if (window.__chartPersonal) window.__chartPersonal.destroy();
  window.__chartPersonal = new Chart(canvas, {
    type: "doughnut",
    data: {
      labels: items.map((i) => i.empresa),
      datasets: [{ data: items.map((i) => i.cantidad), backgroundColor: ["#0d6efd", "#198754", "#dc3545", "#ffc107", "#6f42c1", "#20c997", "#6c757d"] }],
    },
    options: { plugins: { legend: { position: "right" } } },
  });

  const top = eficiencia.top_servicios_por_area || [];
  const tbodyTop = document.querySelector("#tabla-top-area tbody");
  tbodyTop.innerHTML = top
    .map((t) => `<tr><td>${t.codigo}</td><td>${t.nombre}</td><td class="text-end">${Number(t.m2).toFixed(2)}</td></tr>`)
    .join("");
}

document.getElementById("applyFiltros")?.addEventListener("click", () => cargarVistaEficiencia());
cargarVistaEficiencia();

