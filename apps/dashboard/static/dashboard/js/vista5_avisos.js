async function cargarVistaAvisos() {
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

  let data, resumen;
  try {
    validarRangoFechasUI();
    const qs = periodoQueryString();
    data = await fetchJson(`/api/avisos/detallado/${qs}`);
    resumen = await fetchJson(`/api/avisos/detallado/resumen/${qs}`);
  } catch (e) {
    alert(e?.message || "No se pudo cargar avisos");
    return;
  }

  document.getElementById("kpi-registrados").textContent = resumen.total_registrados ?? "—";
  document.getElementById("kpi-atendidos").textContent = resumen.total_atendidos ?? "—";
  document.getElementById("kpi-pendientes").textContent = resumen.total_pendientes ?? "—";

  const card = document.getElementById("kpi-pendientes-card");
  const colores = { verde: "text-bg-success", amarillo: "text-bg-warning", rojo: "text-bg-danger" };
  if (resumen.semaforo_pendientes && colores[resumen.semaforo_pendientes]) {
    card.classList.add(colores[resumen.semaforo_pendientes]);
  }

  const items = [...(data.items || [])].sort((a, b) => (b.pendientes || 0) - (a.pendientes || 0));
  const tbody = document.querySelector("#tabla-avisos tbody");
  tbody.innerHTML = items
    .map(
      (it) => `
    <tr>
      <td>${it.nombre}</td><td>${it.registrados}</td>
      <td>${it.atendidos}</td><td>${it.pendientes}</td>
      <td>${it.pct_cierre !== null ? (it.pct_cierre * 100).toFixed(1) + "%" : "—"}</td>
    </tr>`
    )
    .join("");

  const canvas = document.getElementById("chart-avisos");
  if (!canvas) return;

  // En la tabla sí mostramos servicios en 0 para evidenciar vacíos,
  // pero en la gráfica los omitimos para no generar ruido visual.
  const chartItems = items.filter((i) => (Number(i.atendidos ?? 0) + Number(i.pendientes ?? 0)) > 0);

  if (window.__chartAvisos) window.__chartAvisos.destroy();
  if (chartItems.length === 0) {
    canvas.style.display = "none";
    return;
  }
  canvas.style.display = "";

  const atendidos = chartItems.map((i) => Number(i.atendidos ?? 0));
  const pendientes = chartItems.map((i) => Number(i.pendientes ?? 0));
  window.__chartAvisos = new Chart(canvas, {
    type: "bar",
    data: {
      labels: chartItems.map((i) => i.nombre),
      datasets: [
        { label: "Atendidos", data: atendidos, backgroundColor: "#28A745" },
        { label: "Pendientes", data: pendientes, backgroundColor: "#DC3545" },
      ],
    },
    options: {
      responsive: true,
      scales: {
        x: { stacked: true },
        y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } },
      },
    },
  });
}

document.getElementById("applyFiltros")?.addEventListener("click", () => cargarVistaAvisos());
cargarVistaAvisos();

