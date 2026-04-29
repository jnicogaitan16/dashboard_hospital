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
from apps.api.tiempo_filtros import (
    ids_tiempos_o_vacio,
    mensaje_si_rango_fechas_invalido,
    parse_fecha_param,
    tiempos_en_rango,
)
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
    codes = _reps_fact_codes()
    qs = FactOcupacionSemanal.objects.filter(tiempo=tiempo, subservicio__codigo__in=codes)
    agg = qs.values("subservicio__codigo", "subservicio__nombre").annotate(
        camas_disponibles=Sum("camas_disponibles"),
        camas_ocupadas=Sum("camas_ocupadas"),
    )

    disp = 0
    ocup = 0
    fact_rows: list[dict] = []
    for row in agg:
        d = int(row.get("camas_disponibles") or 0)
        o = int(row.get("camas_ocupadas") or 0)
        disp += d
        ocup += o
        fact_rows.append(
            {
                "origen": "fact_ocupacion_semanal",
                "subservicio_codigo": row.get("subservicio__codigo"),
                "subservicio_nombre": row.get("subservicio__nombre"),
                "camas_disponibles": d,
                "camas_ocupadas": o,
            }
        )

    uci = _uci_camas_desde_dim_graficos(tiempo)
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
        fd = parse_fecha_param(request.query_params.get("fecha_desde"))
        fh = parse_fecha_param(request.query_params.get("fecha_hasta"))
        modo = (request.query_params.get("kpi") or "reps").strip().lower()

        periodo: dict | None = None
        if fd is not None or fh is not None:
            err = mensaje_si_rango_fechas_invalido(fd, fh)
            if err:
                return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)
            tiempos_list = list(tiempos_en_rango(fd, fh).order_by("fecha_inicio"))
            if not tiempos_list:
                return Response(
                    {
                        "tiempo": None,
                        "periodo": {
                            "fecha_desde": fd.isoformat() if fd else None,
                            "fecha_hasta": fh.isoformat() if fh else None,
                            "semanas_incluidas": 0,
                        },
                        "ocupacion": {
                            "camas_disponibles": 0,
                            "camas_ocupadas": 0,
                            "ocupacion_pct": "0.000",
                            "ocupacion_pct_excel_pma": None,
                            "fuente": "sin_datos_en_periodo",
                        },
                        "avisos": {"total": 0},
                    },
                    status=status.HTTP_200_OK,
                )
            tiempo_ids = [t.pk for t in tiempos_list]
            tiempo_ref = tiempos_list[-1]
            periodo = {
                "fecha_desde": fd.isoformat() if fd else None,
                "fecha_hasta": fh.isoformat() if fh else None,
                "semanas_incluidas": len(tiempos_list),
                "fecha_inicio_min": tiempos_list[0].fecha_inicio.isoformat(),
                "fecha_fin_max": tiempos_list[-1].fecha_fin.isoformat(),
                "criterio_kpi_camas": (
                    "ultima_semana_del_rango"
                    if len(tiempos_list) > 1
                    else "semana_del_filtro"
                ),
            }
            multi = len(tiempo_ids) > 1
        else:
            tiempo_ref = DimTiempo.objects.order_by("-fecha_inicio").first()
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
            tiempo_ids = [tiempo_ref.pk]
            multi = False

        meta: dict | None = None

        # KPI de camas: siempre la última semana del rango (tiempo_ref). Sumar semanas duplicaría la misma capacidad física.
        if modo in {"reps", "reps_hospitalizacion"}:
            disp, ocup, pct, meta = _kpi_ocupacion_reps(tiempo_ref)
            fuente = "reps_mixto_fact_dim_grafico"
            if multi and isinstance(meta, dict):
                meta = {
                    **meta,
                    "alcance_temporal": "Totales de camas y %: última semana del rango (evita contar varias veces las mismas camas).",
                }
        elif modo in {"graficos", "dim_grafico"}:
            kpi = _kpi_ocupacion_desde_dim_graficos(tiempo_ref)
            if kpi is None:
                disp, ocup, pct, meta = _kpi_ocupacion_reps(tiempo_ref)
                fuente = "reps_mixto_fact_dim_grafico_fallback"
                if multi and isinstance(meta, dict):
                    meta = {
                        **meta,
                        "alcance_temporal": "Totales de camas y %: última semana del rango (evita contar varias veces las mismas camas).",
                    }
            else:
                disp, ocup, pct = kpi
                fuente = "dim_grafico"
                meta = None
                if multi:
                    meta = {
                        "nota": (
                            "Varias semanas en el filtro: los totales de camas y % usan la última semana del rango "
                            "(``FactGraficoSemanal`` / gráficos Excel por semana)."
                        ),
                    }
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

    Filtro por rango: ``fecha_desde`` y ``fecha_hasta`` (YYYY-MM-DD) incluyen toda semana
    cuyo [fecha_inicio, fecha_fin] intersecta el rango.
    Sin parámetros: solo la última semana cargada.
    """

    serializer_class = sz.OcupacionListSerializer
    pagination_class = OcupacionPagination

    def list(self, request, *args, **kwargs):
        fd = parse_fecha_param(request.query_params.get("fecha_desde"))
        fh = parse_fecha_param(request.query_params.get("fecha_hasta"))
        err = mensaje_si_rango_fechas_invalido(fd, fh)
        if err:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        qs = (
            FactOcupacionSemanal.objects.select_related("tiempo", "servicio", "subservicio", "hoja_version")
            .order_by("-tiempo__fecha_inicio", "servicio__nombre")
        )

        fd = parse_fecha_param(self.request.query_params.get("fecha_desde"))
        fh = parse_fecha_param(self.request.query_params.get("fecha_hasta"))
        year = self.request.query_params.get("year")
        semana_iso = self.request.query_params.get("semana_iso")
        servicio_id = self.request.query_params.get("servicio_id")
        subservicio_id = self.request.query_params.get("subservicio_id")
        q = (self.request.query_params.get("q") or "").strip()

        if fd is not None or fh is not None:
            ids = ids_tiempos_o_vacio(fd, fh)
            if ids:
                qs = qs.filter(tiempo_id__in=ids)
            else:
                qs = qs.none()
        elif year or semana_iso:
            if year:
                qs = qs.filter(tiempo__year=year)
            if semana_iso:
                qs = qs.filter(tiempo__semana_iso=semana_iso)
        else:
            latest = DimTiempo.objects.order_by("-fecha_inicio").values_list("pk", flat=True).first()
            if latest:
                qs = qs.filter(tiempo_id=latest)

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

        fd = parse_fecha_param(request.query_params.get("fecha_desde"))
        fh = parse_fecha_param(request.query_params.get("fecha_hasta"))
        err = mensaje_si_rango_fechas_invalido(fd, fh)
        if err:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)
        year = request.query_params.get("year")
        semana_iso = request.query_params.get("semana_iso")

        if fd is not None or fh is not None:
            ids = ids_tiempos_o_vacio(fd, fh)
            if ids:
                qs = qs.filter(tiempo_id__in=ids)
            else:
                qs = qs.none()
        elif year or semana_iso:
            if year:
                qs = qs.filter(tiempo__year=year)
            if semana_iso:
                qs = qs.filter(tiempo__semana_iso=semana_iso)
        else:
            latest = DimTiempo.objects.order_by("-fecha_inicio").values_list("pk", flat=True).first()
            if latest:
                qs = qs.filter(tiempo_id=latest)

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
        fd = parse_fecha_param(request.query_params.get("fecha_desde"))
        fh = parse_fecha_param(request.query_params.get("fecha_hasta"))
        err = mensaje_si_rango_fechas_invalido(fd, fh)
        if err:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)

        grafico = DimGrafico.objects.filter(codigo=codigo).first()
        if not grafico:
            return Response({"detail": "Gráfico no encontrado"}, status=status.HTTP_404_NOT_FOUND)

        tiempo_sel: DimTiempo | None = None
        fact: FactGraficoSemanal | None = None

        if fd is not None or fh is not None:
            ids = ids_tiempos_o_vacio(fd, fh)
            if not ids:
                return Response(
                    {"detail": "No hay semanas ISO que intersecten el rango de fechas indicado."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            fact = (
                FactGraficoSemanal.objects.filter(grafico=grafico, tiempo_id__in=ids)
                .select_related("tiempo")
                .order_by("-tiempo__fecha_inicio")
                .first()
            )
            if not fact:
                return Response(
                    {"detail": "No hay datos de gráficos guardados para el período seleccionado."},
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
        if fd is not None or fh is not None:
            ids = ids_tiempos_o_vacio(fd, fh)
            if ids:
                qs = qs.filter(tiempo_id__in=ids)
            else:
                qs = qs.none()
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
        fd = data.get("fecha_desde")
        fh = data.get("fecha_hasta")
        if fd is not None or fh is not None:
            ids = ids_tiempos_o_vacio(fd, fh)
            if ids:
                qs = qs.filter(tiempo_id__in=ids)
            else:
                qs = qs.none()
        elif "year" in data or "semana_iso" in data:
            if "year" in data:
                qs = qs.filter(tiempo__year=data["year"])
            if "semana_iso" in data:
                qs = qs.filter(tiempo__semana_iso=data["semana_iso"])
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

