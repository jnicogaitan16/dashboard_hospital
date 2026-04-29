async function cargarVistaAvisos() {
  function periodoQueryString() {
    const p = new URLSearchParams();
    const year = document.getElementById("year")?.value?.trim();
    const semana = document.getElementById("semanaIso")?.value?.trim();
    if (semana) {
      if (!year) throw new Error("Debe indicar el año junto con la semana ISO.");
      p.set("year", year);
      p.set("semana_iso", semana);
    }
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

  // En algunas cargas puede llegar más de una fila por servicio (mismo código).
  // Consolidamos para evitar duplicados en tabla y gráfico.
  const byCodigo = new Map();
  for (const it of data.items || []) {
    const codigo = String(it.codigo || it.nombre || "").trim();
    if (!codigo) continue;
    const acc = byCodigo.get(codigo) || {
      codigo,
      nombre: it.nombre,
      registrados: 0,
      atendidos: 0,
      pendientes: 0,
    };
    acc.nombre = acc.nombre || it.nombre;
    acc.registrados += Number(it.registrados || 0);
    acc.atendidos += Number(it.atendidos || 0);
    acc.pendientes += Number(it.pendientes || 0);
    byCodigo.set(codigo, acc);
  }
  const items = [...byCodigo.values()].map((x) => ({
    ...x,
    pct_cierre: x.registrados > 0 ? x.atendidos / x.registrados : null,
  })).sort((a, b) => (b.pendientes || 0) - (a.pendientes || 0));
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

window.addEventListener("hb-periodo-changed", () => cargarVistaAvisos());
cargarVistaAvisos();

