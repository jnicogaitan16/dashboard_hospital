function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

const COLORES_EMPRESA = [
  "#0d6efd", "#198754", "#dc3545", "#ffc107",
  "#6f42c1", "#20c997", "#6c757d", "#fd7e14",
  "#0dcaf0", "#d63384",
];

const COLORES_ROLES = [
  "#4e79a7", "#f28e2b", "#e15759", "#76b7b2",
  "#59a14f", "#edc948", "#b07aa1", "#ff9da7",
  "#9c755f", "#bab0ac",
];

let _personalItems = [];
let _chartDetalle = null;

function mostrarDetalleEmpresa(index) {
  const item = _personalItems[index];
  if (!item) return;

  const titulo = document.getElementById("detalle-titulo");
  const contenido = document.getElementById("detalle-contenido");
  const color = COLORES_EMPRESA[index % COLORES_EMPRESA.length];

  titulo.innerHTML = `<span style="color:${color}">&#9679;</span> ${item.empresa} <span class="badge bg-secondary">${item.cantidad}</span>`;

  const roles = item.roles || [];
  if (roles.length === 0) {
    contenido.innerHTML = '<div class="d-flex align-items-center justify-content-center text-muted" style="min-height:200px">Sin detalle de roles</div>';
    return;
  }

  contenido.innerHTML = '<canvas id="chart-detalle-empresa" height="160"></canvas>';
  const ctx = document.getElementById("chart-detalle-empresa");

  if (_chartDetalle) _chartDetalle.destroy();

  _chartDetalle = new Chart(ctx, {
    type: "doughnut",
    data: {
      labels: roles.map(function (r) { return r.rol + " (" + r.cantidad + ")"; }),
      datasets: [{
        data: roles.map(function (r) { return r.cantidad; }),
        backgroundColor: roles.map(function (_, i) { return COLORES_ROLES[i % COLORES_ROLES.length]; }),
      }],
    },
    options: {
      responsive: true,
      plugins: {
        legend: {
          position: "right",
          labels: { usePointStyle: true, padding: 10, font: { size: 11 } },
        },
        tooltip: {
          callbacks: {
            label: function (context) {
              var total = context.dataset.data.reduce(function (a, b) { return a + b; }, 0);
              var pct = total > 0 ? ((context.parsed / total) * 100).toFixed(1) : 0;
              return context.label + " - " + pct + "%";
            },
          },
        },
      },
    },
  });
}

async function cargarVistaEficiencia() {
  function periodoQueryString() {
    var p = new URLSearchParams();
    var year = document.getElementById("year");
    var semana = document.getElementById("semanaIso");
    var yearVal = year ? year.value.trim() : "";
    var semanaVal = semana ? semana.value.trim() : "";
    if (semanaVal) {
      if (!yearVal) throw new Error("Debe indicar el año junto con la semana ISO.");
      p.set("year", yearVal);
      p.set("semana_iso", semanaVal);
    }
    var s = p.toString();
    return s ? "?" + s : "";
  }

  async function fetchJson(url) {
    var r = await fetch(url, { credentials: "same-origin" });
    var body = null;
    try {
      body = await r.json();
    } catch (_e) {
      body = null;
    }
    if (!r.ok) {
      var msg = (body && (body.detail || body.error)) || "Error " + r.status + " al cargar " + url;
      throw new Error(msg);
    }
    return body;
  }

  var personal, eficiencia;
  try {
    var qs = periodoQueryString();
    var results = await Promise.all([fetchJson("/api/personal/por-empresa/" + qs), fetchJson("/api/eficiencia/" + qs)]);
    personal = results[0];
    eficiencia = results[1];
  } catch (e) {
    alert(e.message || "No se pudo cargar eficiencia");
    return;
  }

  setText("kpi-personal", personal.total_trabajadores != null ? personal.total_trabajadores : "—");
  var ap = personal.agregados_por_tipo || {};
  setText(
    "kpi-personal-desglose",
    "Operadora: " + (ap.OPERADORA || 0) + " · Subcontratista: " + (ap.SUBCONTRATISTA || 0) + " · Operativo: " + (ap.OPERATIVO || 0) + " · Interventoría: " + (ap.INTERVENTORIA || 0)
  );

  var kpis = eficiencia.kpis || {};
  setText("kpi-avisos-trabajador", kpis.avisos_atendidos_por_trabajador !== undefined ? Number(kpis.avisos_atendidos_por_trabajador).toFixed(2) : "—");

  _personalItems = personal.items || [];
  var canvas = document.getElementById("chart-personal");
  if (!canvas) return;
  if (window.__chartPersonal) window.__chartPersonal.destroy();
  if (_chartDetalle) { _chartDetalle.destroy(); _chartDetalle = null; }

  var colors = _personalItems.map(function (_, i) { return COLORES_EMPRESA[i % COLORES_EMPRESA.length]; });

  window.__chartPersonal = new Chart(canvas, {
    type: "doughnut",
    data: {
      labels: _personalItems.map(function (i) { return i.empresa; }),
      datasets: [{ data: _personalItems.map(function (i) { return i.cantidad; }), backgroundColor: colors }],
    },
    options: {
      responsive: true,
      plugins: {
        legend: {
          position: "right",
          labels: { usePointStyle: true, padding: 12 },
        },
      },
      onClick: function (_event, elements) {
        if (elements.length > 0) {
          mostrarDetalleEmpresa(elements[0].index);
        }
      },
      onHover: function (event, elements) {
        event.native.target.style.cursor = elements.length > 0 ? "pointer" : "default";
      },
    },
  });

  var detalleContenido = document.getElementById("detalle-contenido");
  if (_personalItems.length > 0) {
    mostrarDetalleEmpresa(0);
  } else if (detalleContenido) {
    detalleContenido.innerHTML = '<div class="d-flex align-items-center justify-content-center text-muted" style="min-height:200px"><span>Sin datos de personal</span></div>';
  }
}

window.addEventListener("hb-periodo-changed", function () { cargarVistaEficiencia(); });
cargarVistaEficiencia();
