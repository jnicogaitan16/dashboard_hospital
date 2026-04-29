from __future__ import annotations

import os
import re
import tempfile
from decimal import Decimal

from django.db.models import F, Sum
from django.db import models
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.api import serializers as sz
from apps.core.models import (
    DimGrafico,
    DimHojaVersion,
    DimTiempo,
    FactAvisosSemanal,
    FactGraficoSemanal,
    FactOcupacionSemanal,
)
from apps.etl.extractors import ExtractorCalculoOcupacion, ExtractorGraficas
from apps.etl.loaders import load_ficha_semanal
from apps.etl.transformers import transform_graficas, transform_ocupacion


FILTRO_RANGO_FECHAS_DEPRECADO_MSG = (
    "El filtro por rango (fecha_desde/fecha_hasta) fue deshabilitado. "
    "Use year y semana_iso para consultar una semana específica."
)


def _tiempo_ref_desde_semana_iso_params(query_params) -> DimTiempo | None:
    """
    Week-only: si vienen year+semana_iso, devuelve esa semana; si no vienen, última semana disponible.
    Si viene solo uno de los dos, o se intenta usar fecha_desde/fecha_hasta, lanza ValueError.
    """
    # Rechazar explícitamente el filtro por rango de fechas para evitar ambigüedad.
    if query_params.get("fecha_desde") is not None or query_params.get("fecha_hasta") is not None:
        raise ValueError(FILTRO_RANGO_FECHAS_DEPRECADO_MSG)

    year_raw = query_params.get("year")
    semana_raw = query_params.get("semana_iso")

    if year_raw is None and semana_raw is None:
        return DimTiempo.objects.order_by("-fecha_inicio").first()

    if year_raw is None or semana_raw is None:
        raise ValueError("Debe indicar ambos parámetros: year y semana_iso.")

    try:
        year = int(str(year_raw))
        semana_iso = int(str(semana_raw))
    except ValueError:
        raise ValueError("Parámetros inválidos: year y semana_iso deben ser enteros.")

    if semana_iso < 1 or semana_iso > 53:
        raise ValueError("Parámetro inválido: semana_iso debe estar entre 1 y 53.")

    return DimTiempo.objects.filter(year=year, semana_iso=semana_iso).first()


def _parse_week_pair(query_params, prefix: str) -> tuple[int, int] | None:
    y_raw = query_params.get(f"{prefix}_year")
    w_raw = query_params.get(f"{prefix}_semana_iso")
    if y_raw is None and w_raw is None:
        return None
    if y_raw is None or w_raw is None:
        raise ValueError(f"Debe indicar ambos parámetros: {prefix}_year y {prefix}_semana_iso.")
    try:
        y = int(str(y_raw))
        w = int(str(w_raw))
    except ValueError:
        raise ValueError(f"Parámetros inválidos: {prefix}_year y {prefix}_semana_iso deben ser enteros.")
    if w < 1 or w > 53:
        raise ValueError(f"Parámetro inválido: {prefix}_semana_iso debe estar entre 1 y 53.")
    return y, w


def _cfg_grafico_para_tiempo(g: DimGrafico, tiempo_ref: DimTiempo | None) -> dict:
    """Series persistidas por semana (``FactGraficoSemanal``) o plantilla en ``DimGrafico``."""
    if tiempo_ref is not None:
        fact = FactGraficoSemanal.objects.filter(grafico=g, tiempo=tiempo_ref).only("config").first()
        if fact and isinstance(fact.config, dict) and fact.config:
            return fact.config
    return g.config or {}


def _normalize_pct_value(y: Decimal) -> Decimal:
    if y <= Decimal("1.0001") and y >= Decimal("0"):
        return y * Decimal("100")
    return y


def _classify_grafico_serie_label(label: str) -> str | None:
    """
    Clasifica series típicas de los charts del Excel.

    Importante: en español, "OCUPACIÓN ..." contiene la subcadena "OCUP", pero NO es %.
    Por eso el orden debe priorizar '%' antes que 'OCUP'.
    """
    u = (label or "").upper()
    if "%" in u or "PORCENTAJE" in u:
        return "pct"
    if "OCUP" in u:
        return "ocup"
    if "DISPONIBLE" in u or "INFRA" in u:
        return "disp"
    return None


# Criterio REPS (Hospital Bosa): camas de hospitalización adultos (MI + cirugía) + UCI + intermedios.
# La UCI no siempre llega como fila en `FactOcupacionSemanal`; se complementa desde el gráfico dedicado.
REPS_FACT_SUBSERVICIO_CODES_DEFAULT = ("U-2.4.2.", "U-2.4.4.", "U-2.4.8.")
REPS_UCI_CHART_CODIGO_DEFAULT = "cuidados_intensivos_adultos_cuidados_intermedios_adultos_vista_2"


def _reps_fact_codes() -> tuple[str, ...]:
    raw = (os.environ.get("REPS_SUBSERVICIO_CODES") or "").strip()
    if not raw:
        return REPS_FACT_SUBSERVICIO_CODES_DEFAULT
    parts = [p.strip() for p in re.split(r"[;,]", raw) if p.strip()]
    return tuple(parts) if parts else REPS_FACT_SUBSERVICIO_CODES_DEFAULT


def _reps_uci_chart_codigo() -> str:
    return (os.environ.get("REPS_UCI_CHART_CODIGO") or "").strip() or REPS_UCI_CHART_CODIGO_DEFAULT


def _env_int(name: str) -> int | None:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _points_by_x_from_serie(serie: dict) -> dict[str, list[Decimal]]:
    out: dict[str, list[Decimal]] = {}
    for p in serie.get("data") or []:
        if not isinstance(p, dict):
            continue
        x = str(p.get("x") or "").strip()
        if not x:
            continue
        y = p.get("y")
        if y is None:
            continue
        out.setdefault(x, []).append(Decimal(str(y)))
    return out


def _best_disp_ocup_pct_triple(
    disp_list: list[Decimal], ocup_list: list[Decimal], pct_list: list[Decimal]
) -> tuple[Decimal, Decimal, Decimal] | None:
    """
    Cuando Excel duplica categorías (mismo x repetido), intentamos elegir la terna (disp,ocup,%)
    más consistente (menor error entre ocup/disp y %).
    """
    best: tuple[Decimal, Decimal, Decimal, Decimal] | None = None  # (err, disp, ocup, pct)
    for d, o, p in zip(disp_list, ocup_list, pct_list):
        if d <= 0 or p <= 0:
            continue
        calc_pct = (o / d) * Decimal("100")
        err = (calc_pct - p).copy_abs()
        cand = (err, d, o, p)
        if best is None or err < best[0]:
            best = cand
    return None if best is None else (best[1], best[2], best[3])


def _uci_camas_desde_dim_grafico_codigo(codigo: str, tiempo_ref: DimTiempo | None = None) -> tuple[int, int] | None:
    g = DimGrafico.objects.filter(codigo=codigo, es_activo=True).first()
    if not g:
        return None
    cfg = _cfg_grafico_para_tiempo(g, tiempo_ref)
    if cfg.get("source") != "excel_charts":
        return None

    disp_s = ocup_s = pct_s = None
    for s in cfg.get("series") or []:
        if not isinstance(s, dict):
            continue
        kind = _classify_grafico_serie_label(str(s.get("label") or ""))
        if kind == "disp":
            disp_s = s
        elif kind == "ocup":
            ocup_s = s
        elif kind == "pct":
            pct_s = s

    if not isinstance(ocup_s, dict) or not isinstance(pct_s, dict) or not isinstance(disp_s, dict):
        return None

    disp_by_x = _points_by_x_from_serie(disp_s)
    ocup_by_x = _points_by_x_from_serie(ocup_s)
    pct_by_x = _points_by_x_from_serie(pct_s)

    total_disp = Decimal("0")
    total_ocup = Decimal("0")
    any_uci = False

    for x, o_list in ocup_by_x.items():
        xl = x.lower()
        if "intens" not in xl:
            continue
        if "intermed" in xl:
            continue

        d_list = disp_by_x.get(x) or []
        p_list = pct_by_x.get(x) or []
        m = min(len(d_list), len(o_list), len(p_list))
        if m <= 0:
            continue

        triple = _best_disp_ocup_pct_triple(d_list[:m], o_list[:m], p_list[:m])
        if triple is None:
            continue
        d, o, _p = triple
        total_disp += d
        total_ocup += o
        any_uci = True

    if not any_uci:
        return None

    disp_i = int(total_disp.to_integral_value(rounding="ROUND_HALF_UP"))
    ocup_i = int(total_ocup.to_integral_value(rounding="ROUND_HALF_UP"))
    return disp_i, ocup_i


def _uci_camas_desde_dim_graficos(tiempo_ref: DimTiempo | None = None) -> tuple[int, int, str] | None:
    """
    Busca UCI en cualquier `DimGrafico` activo (no depende del `codigo`, que puede quedar desalineado
    con el título si Excel/openpyxl entregan títulos inconsistentes).
    """
    total_disp = Decimal("0")
    total_ocup = Decimal("0")
    codigos: list[str] = []

    for g in DimGrafico.objects.filter(es_activo=True).order_by("nombre"):
        cfg = _cfg_grafico_para_tiempo(g, tiempo_ref)
        if cfg.get("source") != "excel_charts":
            continue

        disp_s = ocup_s = pct_s = None
        for s in cfg.get("series") or []:
            if not isinstance(s, dict):
                continue
            kind = _classify_grafico_serie_label(str(s.get("label") or ""))
            if kind == "disp":
                disp_s = s
            elif kind == "ocup":
                ocup_s = s
            elif kind == "pct":
                pct_s = s

        if not (isinstance(disp_s, dict) and isinstance(ocup_s, dict) and isinstance(pct_s, dict)):
            continue

        disp_by_x = _points_by_x_from_serie(disp_s)
        ocup_by_x = _points_by_x_from_serie(ocup_s)
        pct_by_x = _points_by_x_from_serie(pct_s)

        chart_found = False
        for x, o_list in ocup_by_x.items():
            xl = x.lower()
            if "intens" not in xl or "intermed" in xl:
                continue
            d_list = disp_by_x.get(x) or []
            p_list = pct_by_x.get(x) or []
            m = min(len(d_list), len(o_list), len(p_list))
            if m <= 0:
                continue
            triple = _best_disp_ocup_pct_triple(d_list[:m], o_list[:m], p_list[:m])
            if triple is None:
                continue
            d, o, _p = triple
            total_disp += d
            total_ocup += o
            chart_found = True

        if chart_found:
            codigos.append(g.codigo)

    if not codigos:
        return None

    disp_i = int(total_disp.to_integral_value(rounding="ROUND_HALF_UP"))
    ocup_i = int(total_ocup.to_integral_value(rounding="ROUND_HALF_UP"))
    return disp_i, ocup_i, ",".join(sorted(set(codigos)))


def _kpi_ocupacion_reps(tiempo: DimTiempo) -> tuple[int, int, Decimal, dict]:
    # Fuente preferida: hoja `Cálculo` (O=Total, P=Ocupados) persistida en DimTiempo.metadata.
    # Esto alinea el KPI con las validaciones del usuario (columnas Total/Ocupados juntas).
    md = tiempo.metadata or {}
    keys = (
        "reps_u242_disp",
        "reps_u242_ocup",
        "reps_u244_disp",
        "reps_u244_ocup",
        "reps_uci_intens_disp",
        "reps_uci_intens_ocup",
        "reps_uci_inter_disp",
        "reps_uci_inter_ocup",
    )
    if all(md.get(k) is not None for k in keys):
        u242_d, u242_o = int(md["reps_u242_disp"]), int(md["reps_u242_ocup"])
        u244_d, u244_o = int(md["reps_u244_disp"]), int(md["reps_u244_ocup"])
        ui_d, ui_o = int(md["reps_uci_intens_disp"]), int(md["reps_uci_intens_ocup"])
        um_d, um_o = int(md["reps_uci_inter_disp"]), int(md["reps_uci_inter_ocup"])
        disp = u242_d + u244_d + ui_d + um_d
        ocup = u242_o + u244_o + ui_o + um_o
        pct = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")
        meta = {
            "criterio": "reps_4_bloques_desde_calculo",
            "componentes": [
                {
                    "origen": "calculo_excel",
                    "subservicio_codigo": "U-2.4.2.",
                    "subservicio_nombre": "Hospitalización adultos (medicina interna)",
                    "camas_disponibles": u242_d,
                    "camas_ocupadas": u242_o,
                },
                {
                    "origen": "calculo_excel",
                    "subservicio_codigo": "U-2.4.4.",
                    "subservicio_nombre": "Hospitalización adultos (cirugía)",
                    "camas_disponibles": u244_d,
                    "camas_ocupadas": u244_o,
                },
                {
                    "origen": "calculo_excel",
                    "subservicio_codigo": "U-2.4.8.",
                    "subservicio_nombre": "Cuidados intensivos adultos",
                    "camas_disponibles": ui_d,
                    "camas_ocupadas": ui_o,
                },
                {
                    "origen": "calculo_excel",
                    "subservicio_codigo": "U-2.4.8.",
                    "subservicio_nombre": "Cuidados intermedios adultos",
                    "camas_disponibles": um_d,
                    "camas_ocupadas": um_o,
                },
            ],
        }
        return disp, ocup, pct.quantize(Decimal("0.001")), meta

    codes = _reps_fact_codes()
    qs = FactOcupacionSemanal.objects.filter(tiempo=tiempo, subservicio__codigo__in=codes)
    agg = qs.values("subservicio__codigo", "subservicio__nombre").annotate(
        camas_disponibles=Sum("camas_disponibles"),
        camas_ocupadas=Sum("camas_ocupadas"),
    )

    disp = 0
    ocup = 0
    fact_rows: list[dict] = []
    # Si el hecho ya trae UCI+intermedios (p.ej. U-2.4.8. desde "Cálculo Ocupación"),
    # NO debemos volver a sumar UCI desde `dim_grafico` (evita doble conteo y desalineación 215 vs 226).
    fact_incluye_uci_intermedios = False
    # Desglose opcional (Excel hoja `Cálculo`): intensivos e intermedios por separado.
    reps_uci_intens = (
        md.get("reps_uci_intens_disp"),
        md.get("reps_uci_intens_ocup"),
    )
    reps_uci_inter = (
        md.get("reps_uci_inter_disp"),
        md.get("reps_uci_inter_ocup"),
    )
    tiene_desglose_uci = all(v is not None for v in (*reps_uci_intens, *reps_uci_inter))
    for row in agg:
        d = int(row.get("camas_disponibles") or 0)
        o = int(row.get("camas_ocupadas") or 0)
        disp += d
        ocup += o
        sc = (row.get("subservicio__codigo") or "").strip()
        if sc == "U-2.4.8." and d > 0:
            fact_incluye_uci_intermedios = True
        if sc == "U-2.4.8." and tiene_desglose_uci:
            # Mostrar como 2 bloques (tal como Excel), conservando el mismo código.
            d1, o1 = int(reps_uci_intens[0]), int(reps_uci_intens[1])
            d2, o2 = int(reps_uci_inter[0]), int(reps_uci_inter[1])
            fact_rows.append(
                {
                    "origen": "fact_ocupacion_semanal",
                    "subservicio_codigo": "U-2.4.8.",
                    "subservicio_nombre": "Cuidados intensivos adultos",
                    "camas_disponibles": d1,
                    "camas_ocupadas": o1,
                }
            )
            fact_rows.append(
                {
                    "origen": "fact_ocupacion_semanal",
                    "subservicio_codigo": "U-2.4.8.",
                    "subservicio_nombre": "Cuidados intermedios adultos",
                    "camas_disponibles": d2,
                    "camas_ocupadas": o2,
                }
            )
        else:
            fact_rows.append(
                {
                    "origen": "fact_ocupacion_semanal",
                    "subservicio_codigo": row.get("subservicio__codigo"),
                    "subservicio_nombre": row.get("subservicio__nombre"),
                    "camas_disponibles": d,
                    "camas_ocupadas": o,
                }
            )

    uci = None if fact_incluye_uci_intermedios else _uci_camas_desde_dim_graficos(tiempo)
    uci_row = None
    if uci is not None:
        u_disp, u_ocup, u_codigos = uci
        uci_row = {
            "origen": "dim_grafico",
            "grafico_codigo": u_codigos,
            "nota": "UCI: categorías cuyo nombre contiene 'intens' y no 'intermed' (puede aparecer en más de un chart si hay duplicados).",
            "camas_disponibles": u_disp,
            "camas_ocupadas": u_ocup,
        }

        forced_disp = _env_int("REPS_UCI_CAMAS_DISPONIBLES")
        forced_ocup = _env_int("REPS_UCI_CAMAS_OCUPADAS")
        if forced_disp is not None or forced_ocup is not None:
            uci_row["override_env"] = {"REPS_UCI_CAMAS_DISPONIBLES": forced_disp, "REPS_UCI_CAMAS_OCUPADAS": forced_ocup}
            if forced_disp is not None and forced_disp != u_disp:
                uci_row["alerta"] = (
                    f"REPS_UCI_CAMAS_DISPONIBLES={forced_disp} reemplaza el valor inferido desde gráficos ({u_disp})."
                )
            if forced_ocup is not None and forced_ocup != u_ocup:
                uci_row.setdefault("alerta", "")
                uci_row["alerta"] = (uci_row.get("alerta") or "") + (
                    f" REPS_UCI_CAMAS_OCUPADAS={forced_ocup} reemplaza el valor inferido desde gráficos ({u_ocup})."
                )

        u_disp_f = forced_disp if forced_disp is not None else u_disp
        u_ocup_f = forced_ocup if forced_ocup is not None else u_ocup
        disp += u_disp_f
        ocup += u_ocup_f
        uci_row["camas_disponibles_aplicadas"] = u_disp_f
        uci_row["camas_ocupadas_aplicadas"] = u_ocup_f

    pct = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")
    meta = {
        "criterio": "reps_hospitalizacion_adultos_mi_cirugia_uci_intermedios",
        "fact_subservicio_codigos": list(codes),
        "componentes": [*fact_rows, *([uci_row] if uci_row else [])],
    }
    return disp, ocup, pct.quantize(Decimal("0.001")), meta


def _kpi_ocupacion_desde_dim_graficos(tiempo_ref: DimTiempo | None = None) -> tuple[int, int, Decimal] | None:
    """
    KPI global alineado con los gráficos del Excel (``FactGraficoSemanal`` por semana
    o ``DimGrafico.config`` si aún no hay hecho).
    """
    total_disp = Decimal("0")
    total_ocup = Decimal("0")

    graficos = DimGrafico.objects.filter(es_activo=True).order_by("nombre")
    any_point = False

    for g in graficos:
        cfg = _cfg_grafico_para_tiempo(g, tiempo_ref)
        if cfg.get("source") != "excel_charts":
            continue
        series = cfg.get("series")
        if not isinstance(series, list):
            continue

        disp_series = None
        ocup_series = None
        pct_series = None
        for s in series:
            if not isinstance(s, dict):
                continue
            kind = _classify_grafico_serie_label(str(s.get("label") or ""))
            if kind == "pct":
                pct_series = s
            elif kind == "ocup":
                ocup_series = s
            elif kind == "disp":
                disp_series = s

        if not isinstance(ocup_series, dict):
            continue

        disp_map: dict[str, Decimal] = {}
        if isinstance(disp_series, dict):
            for p in disp_series.get("data") or []:
                if not isinstance(p, dict):
                    continue
                x = str(p.get("x") or "").strip()
                if not x:
                    continue
                y = p.get("y")
                if y is None:
                    continue
                disp_map[x] = disp_map.get(x, Decimal("0")) + Decimal(str(y))

        pct_map: dict[str, Decimal] = {}
        if isinstance(pct_series, dict):
            for p in pct_series.get("data") or []:
                if not isinstance(p, dict):
                    continue
                x = str(p.get("x") or "").strip()
                if not x:
                    continue
                y = p.get("y")
                if y is None:
                    continue
                pct_map[x] = _normalize_pct_value(Decimal(str(y)))

        for p in ocup_series.get("data") or []:
            if not isinstance(p, dict):
                continue
            x = str(p.get("x") or "").strip()
            if not x:
                continue
            y = p.get("y")
            if y is None:
                continue
            ocup = Decimal(str(y))

            disp = disp_map.get(x)
            if disp is None and x in pct_map and pct_map[x] > Decimal("0"):
                disp = (ocup * Decimal("100")) / pct_map[x]
            if disp is None:
                continue

            total_disp += disp
            total_ocup += ocup
            any_point = True

    if not any_point:
        return None

    disp_i = int(total_disp.to_integral_value(rounding="ROUND_HALF_UP"))
    ocup_i = int(total_ocup.to_integral_value(rounding="ROUND_HALF_UP"))
    pct = Decimal("0") if disp_i <= 0 else (Decimal(ocup_i) / Decimal(disp_i)) * Decimal("100")
    return disp_i, ocup_i, pct.quantize(Decimal("0.001"))


class DashboardViewSet(viewsets.ViewSet):
    """
    GET /api/dashboard/resumen/
    """

    @action(detail=False, methods=["get"], url_path="resumen")
    def resumen(self, request):
        modo = (request.query_params.get("kpi") or "reps").strip().lower()
        try:
            tiempo_ref = _tiempo_ref_desde_semana_iso_params(request.query_params)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if not tiempo_ref:
            return Response(
                {
                    "tiempo": None,
                    "periodo": None,
                    "ocupacion": {
                        "camas_disponibles": 0,
                        "camas_ocupadas": 0,
                        "ocupacion_pct": "0.000",
                        "ocupacion_pct_excel_pma": None,
                        "fuente": "sin_datos",
                    },
                    "avisos": {"total": 0},
                },
                status=status.HTTP_200_OK,
            )

        periodo: dict | None = None
        tiempo_ids = [tiempo_ref.pk]
        multi = False

        meta: dict | None = None

        # Week-only: KPI alineado estrictamente a la semana seleccionada.
        if modo in {"reps", "reps_hospitalizacion"}:
            disp, ocup, pct, meta = _kpi_ocupacion_reps(tiempo_ref)
            fuente = "reps_mixto_fact_dim_grafico"
        elif modo in {"graficos", "dim_grafico"}:
            kpi = _kpi_ocupacion_desde_dim_graficos(tiempo_ref)
            if kpi is None:
                disp, ocup, pct, meta = _kpi_ocupacion_reps(tiempo_ref)
                fuente = "reps_mixto_fact_dim_grafico_fallback"
            else:
                disp, ocup, pct = kpi
                fuente = "dim_grafico"
                meta = None
        else:
            qs_ocu = FactOcupacionSemanal.objects.filter(tiempo=tiempo_ref)
            grouped = qs_ocu.values("servicio_id", "subservicio_id").annotate(
                camas_disponibles=Sum("camas_disponibles"),
                camas_ocupadas=Sum("camas_ocupadas"),
            )
            disp = 0
            ocup = 0
            for row in grouped:
                disp += int(row.get("camas_disponibles") or 0)
                ocup += int(row.get("camas_ocupadas") or 0)
            pct = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")
            pct = pct.quantize(Decimal("0.001"))
            fuente = "fact_ocupacion_semanal"

        total_avisos = (
            FactAvisosSemanal.objects.filter(tiempo_id__in=tiempo_ids).aggregate(total=Sum("cantidad"))["total"] or 0
        )

        pct_excel_pma_str: str | None = None
        md = tiempo_ref.metadata or {}
        raw_pma = md.get("excel_pct_operacion_pma")
        if raw_pma is not None:
            d = Decimal(str(raw_pma))
            d100 = _normalize_pct_value(d) if d <= Decimal("1.0001") and d >= Decimal("0") else d
            pct_excel_pma_str = f"{d100.quantize(Decimal('0.001'))}"

        payload = {
            "tiempo": sz.DimTiempoSerializer(tiempo_ref).data,
            "periodo": periodo,
            "ocupacion": {
                "camas_disponibles": disp,
                "camas_ocupadas": ocup,
                "ocupacion_pct": f"{pct}",
                "ocupacion_pct_excel_pma": pct_excel_pma_str,
                "fuente": fuente,
                **({"meta": meta} if meta else {}),
            },
            "avisos": {"total": int(total_avisos)},
        }
        return Response(payload, status=status.HTTP_200_OK)


class OcupacionPagination(PageNumberPagination):
    """100 filas por página; no se expone `page_size` en la API."""

    page_size = 100

    def get_page_size(self, request):  # type: ignore[override]
        return self.page_size


class OcupacionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    GET /api/ocupacion/
    GET /api/ocupacion/{id}/

    Week-only: filtro por ``year`` + ``semana_iso`` para una semana específica.
    Sin parámetros: solo la última semana cargada.
    """

    serializer_class = sz.OcupacionListSerializer
    pagination_class = OcupacionPagination

    def list(self, request, *args, **kwargs):
        # Validación explícita para rangos (solo Detalle).
        try:
            desde = _parse_week_pair(request.query_params, "desde")
            hasta = _parse_week_pair(request.query_params, "hasta")
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if (desde is None) ^ (hasta is None):
            return Response(
                {"detail": "Para usar rango debe indicar desde_year/desde_semana_iso y hasta_year/hasta_semana_iso."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if desde is not None and hasta is not None:
            t_desde = DimTiempo.objects.filter(year=desde[0], semana_iso=desde[1]).first()
            t_hasta = DimTiempo.objects.filter(year=hasta[0], semana_iso=hasta[1]).first()
            if not t_desde or not t_hasta:
                return Response({"detail": "Semana no encontrada para el rango indicado."}, status=status.HTTP_400_BAD_REQUEST)
            if t_hasta.fecha_inicio < t_desde.fecha_inicio:
                return Response(
                    {"detail": "La semana «Hasta» no puede ser menor que la semana «Desde»."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = (
            FactOcupacionSemanal.objects.select_related("tiempo", "servicio", "subservicio", "hoja_version")
            .order_by("-tiempo__fecha_inicio", "servicio__nombre")
        )

        # Excepción: para la vista Detalle permitimos rango por semanas (desde/hasta) explícitas.
        try:
            desde = _parse_week_pair(self.request.query_params, "desde")
            hasta = _parse_week_pair(self.request.query_params, "hasta")
        except ValueError:
            return qs.none()

        if desde is not None or hasta is not None:
            if desde is None or hasta is None:
                return qs.none()
            t_desde = DimTiempo.objects.filter(year=desde[0], semana_iso=desde[1]).first()
            t_hasta = DimTiempo.objects.filter(year=hasta[0], semana_iso=hasta[1]).first()
            if not t_desde or not t_hasta:
                return qs.none()
            if t_hasta.fecha_inicio < t_desde.fecha_inicio:
                return qs.none()
            tiempos_ids = list(
                DimTiempo.objects.filter(
                    fecha_inicio__gte=t_desde.fecha_inicio, fecha_inicio__lte=t_hasta.fecha_inicio
                ).values_list("pk", flat=True)
            )
            if tiempos_ids:
                qs = qs.filter(tiempo_id__in=tiempos_ids)
            else:
                qs = qs.none()
        else:
            try:
                tiempo_ref = _tiempo_ref_desde_semana_iso_params(self.request.query_params)
            except ValueError:
                return qs.none()
            if tiempo_ref:
                qs = qs.filter(tiempo=tiempo_ref)
            else:
                qs = qs.none()
        servicio_id = self.request.query_params.get("servicio_id")
        subservicio_id = self.request.query_params.get("subservicio_id")
        q = (self.request.query_params.get("q") or "").strip()

        if servicio_id:
            qs = qs.filter(servicio_id=servicio_id)
        if subservicio_id:
            qs = qs.filter(subservicio_id=subservicio_id)
        if q:
            qs = qs.filter(
                models.Q(servicio__nombre__icontains=q)
                | models.Q(servicio__codigo__icontains=q)
                | models.Q(subservicio__nombre__icontains=q)
                | models.Q(subservicio__codigo__icontains=q)
            )

        return qs


class AvisosViewSet(viewsets.ViewSet):
    """
    GET /api/avisos/por-origen/
    """

    @action(detail=False, methods=["get"], url_path="por-origen")
    def por_origen(self, request):
        qs = FactAvisosSemanal.objects.select_related("origen_aviso")
        try:
            tiempo_ref = _tiempo_ref_desde_semana_iso_params(request.query_params)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if tiempo_ref:
            qs = qs.filter(tiempo=tiempo_ref)
        else:
            qs = qs.none()

        rows = (
            qs.values(
                origen_id=F("origen_aviso_id"),
                origen_codigo=F("origen_aviso__codigo"),
                origen_nombre=F("origen_aviso__nombre"),
            )
            .annotate(cantidad=Sum("cantidad"))
            .order_by("origen_nombre")
        )
        return Response(sz.AvisosPorOrigenRowSerializer(list(rows), many=True).data, status=status.HTTP_200_OK)


class GraficosViewSet(viewsets.ViewSet):
    """
    GET /api/graficos/
    GET /api/graficos/{codigo}/datos/
    """

    def list(self, request):
        qs = DimGrafico.objects.order_by("nombre")
        q = (request.query_params.get("q") or "").strip()
        if q:
            qs = qs.filter(models.Q(nombre__icontains=q) | models.Q(codigo__icontains=q))
        return Response(sz.DimGraficoSerializer(qs, many=True).data, status=status.HTTP_200_OK)

    def datos(self, request, codigo: str):
        try:
            tiempo_ref = _tiempo_ref_desde_semana_iso_params(request.query_params)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        grafico = DimGrafico.objects.filter(codigo=codigo).first()
        if not grafico:
            return Response({"detail": "Gráfico no encontrado"}, status=status.HTTP_404_NOT_FOUND)

        tiempo_sel: DimTiempo | None = None
        fact: FactGraficoSemanal | None = None
        if tiempo_ref is not None:
            fact = (
                FactGraficoSemanal.objects.filter(grafico=grafico, tiempo=tiempo_ref)
                .select_related("tiempo")
                .first()
            )
            if not fact:
                return Response(
                    {"detail": "No hay datos de gráficos guardados para la semana seleccionada."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            tiempo_sel = fact.tiempo
        else:
            fact = (
                FactGraficoSemanal.objects.filter(grafico=grafico)
                .select_related("tiempo")
                .order_by("-tiempo__fecha_inicio")
                .first()
            )
            if fact:
                tiempo_sel = fact.tiempo

        cfg = (fact.config if fact and isinstance(fact.config, dict) else None) or (grafico.config or {})
        if cfg.get("source") == "excel_charts" and isinstance(cfg.get("series"), list):
            g_data = sz.DimGraficoSerializer(grafico).data
            g_data["config"] = cfg
            payload: dict = {"grafico": g_data, "series": cfg["series"]}
            if tiempo_sel is not None:
                payload["tiempo"] = sz.DimTiempoSerializer(tiempo_sel).data
            else:
                payload["tiempo"] = None
            return Response(sz.GraficoDatosResponseSerializer(payload).data, status=status.HTTP_200_OK)

        # Fallback: dataset genérico basado en ocupación semanal agregada.
        qs = FactOcupacionSemanal.objects.all()
        if tiempo_ref is not None:
            qs = qs.filter(tiempo=tiempo_ref)
        else:
            latest = DimTiempo.objects.order_by("-fecha_inicio").values_list("pk", flat=True).first()
            if latest:
                qs = qs.filter(tiempo_id=latest)

        servicio_id = request.query_params.get("servicio_id")
        if servicio_id:
            qs = qs.filter(servicio_id=servicio_id)

        points = (
            qs.values(x=F("tiempo__fecha_inicio"))
            .annotate(disp=Sum("camas_disponibles"), ocup=Sum("camas_ocupadas"))
            .order_by("x")
        )

        serie_data = []
        for p in points:
            disp = int(p["disp"] or 0)
            ocup = int(p["ocup"] or 0)
            y = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")
            serie_data.append({"x": p["x"], "y": y.quantize(Decimal("0.001"))})

        payload = {
            "grafico": sz.DimGraficoSerializer(grafico).data,
            "series": [{"label": "Ocupación (%)", "data": serie_data}],
            "tiempo": None,
        }
        return Response(sz.GraficoDatosResponseSerializer(payload).data, status=status.HTTP_200_OK)


class VersionesViewSet(viewsets.ViewSet):
    """
    GET /api/versiones/
    """

    def list(self, request):
        qs = DimHojaVersion.objects.select_related("archivo").order_by("-cargado_en")
        nombre_hoja = (request.query_params.get("nombre_hoja") or "").strip()
        vigente = request.query_params.get("es_vigente")
        if nombre_hoja:
            qs = qs.filter(nombre_hoja__icontains=nombre_hoja)
        if vigente in {"0", "1", "true", "false", "True", "False"}:
            qs = qs.filter(es_vigente=str(vigente).lower() in {"1", "true"})
        return Response(sz.SheetVersionSerializer(qs, many=True).data, status=status.HTTP_200_OK)


class SimulacionViewSet(viewsets.ViewSet):
    """
    POST /api/simulacion/calcular/
    (No persiste en BD)
    """

    @action(detail=False, methods=["post"], url_path="calcular")
    def calcular(self, request):
        req = sz.SimulacionCalcularRequestSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        data = req.validated_data

        qs = FactOcupacionSemanal.objects.all()
        if "year" in data or "semana_iso" in data:
            if "year" not in data or "semana_iso" not in data:
                return Response(
                    {"detail": "Debe indicar ambos parámetros: year y semana_iso."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            qs = qs.filter(tiempo__year=data["year"], tiempo__semana_iso=data["semana_iso"])
        else:
            latest = DimTiempo.objects.order_by("-fecha_inicio").values_list("pk", flat=True).first()
            if latest:
                qs = qs.filter(tiempo_id=latest)
        if "servicio_id" in data:
            qs = qs.filter(servicio_id=data["servicio_id"])
        if "subservicio_id" in data:
            qs = qs.filter(subservicio_id=data["subservicio_id"])

        delta_disp = int(data.get("delta_camas_disponibles", 0) or 0)
        delta_ocup = int(data.get("delta_camas_ocupadas", 0) or 0)

        points = (
            qs.values(fecha_inicio=F("tiempo__fecha_inicio"))
            .annotate(disp=Sum("camas_disponibles"), ocup=Sum("camas_ocupadas"))
            .order_by("fecha_inicio")
        )

        out = []
        for p in points:
            disp = max(0, int(p["disp"] or 0) + delta_disp)
            ocup = max(0, int(p["ocup"] or 0) + delta_ocup)
            pct = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")
            out.append(
                {
                    "fecha_inicio": p["fecha_inicio"],
                    "camas_disponibles": disp,
                    "camas_ocupadas": ocup,
                    "ocupacion_pct": pct.quantize(Decimal("0.001")),
                }
            )

        return Response(sz.SimulacionCalcularResponseRowSerializer(out, many=True).data, status=status.HTTP_200_OK)


class TiemposViewSet(viewsets.ViewSet):
    """
    GET /api/tiempos/

    Devuelve las últimas semanas cargadas (DimTiempo) para poblar selects en UI.
    """

    def list(self, request):
        limit_raw = (request.query_params.get("limit") or "").strip()
        limit = 12
        if limit_raw:
            try:
                limit = max(1, min(53, int(limit_raw)))
            except ValueError:
                limit = 12
        qs = DimTiempo.objects.order_by("-fecha_inicio")[:limit]
        return Response(sz.DimTiempoSerializer(qs, many=True).data, status=status.HTTP_200_OK)


class CargarFichaViewSet(viewsets.ViewSet):
    """
    POST /api/cargar-ficha/
    """

    parser_classes = [MultiPartParser, FormParser]

    def create(self, request):
        req = sz.CargarFichaRequestSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        v = req.validated_data

        upload = v["xlsx"]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            for chunk in upload.chunks():
                tmp.write(chunk)
            tmp_path = tmp.name

        # Hashes por hoja (determinista por contenido de celdas)
        import openpyxl
        import hashlib

        wb = openpyxl.load_workbook(tmp_path, read_only=True, data_only=True)
        sheet_hashes: dict[str, str] = {}
        for name in wb.sheetnames:
            ws = wb[name]
            h = hashlib.sha256()
            for row in ws.iter_rows(min_row=1, max_row=200, min_col=1, max_col=50, values_only=True):
                for cell in row:
                    b = ("" if cell is None else str(cell)).encode("utf-8", errors="ignore")
                    h.update(b)
                    h.update(b"\x1f")
                h.update(b"\x1e")
            sheet_hashes[name] = h.hexdigest()

        ocup_raw = ExtractorCalculoOcupacion().extract(tmp_path)
        try:
            gra_raw = ExtractorGraficas().extract(tmp_path)
        except Exception:
            gra_raw = []

        ocup = transform_ocupacion(ocup_raw)
        gra = transform_graficas(gra_raw)

        result = load_ficha_semanal(
            xlsx_path=tmp_path,
            year=v["year"],
            semana_iso=v["semana_iso"],
            fecha_inicio=v["fecha_inicio"],
            fecha_fin=v["fecha_fin"],
            sheet_hashes=sheet_hashes,
            ocupacion_rows=ocup,
            graficas_rows=gra,
        )

        payload = {
            "archivo_id": result.archivo_id,
            "hojas_versionadas": result.hojas_versionadas,
            "inserted_ocupacion": result.inserted_ocupacion,
            "inserted_graficos": result.inserted_graficos,
            "grafico_facts_upsert": result.grafico_facts_upsert,
        }
        return Response(sz.CargarFichaResponseSerializer(payload).data, status=status.HTTP_201_CREATED)

