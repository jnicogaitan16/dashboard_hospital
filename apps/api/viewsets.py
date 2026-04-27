from __future__ import annotations

import tempfile
from decimal import Decimal

from django.db.models import F, Sum
from django.db import models
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.api import serializers as sz
from apps.core.models import (
    DimGrafico,
    DimHojaVersion,
    DimTiempo,
    FactAvisosSemanal,
    FactOcupacionSemanal,
)
from apps.etl.extractors import ExtractorCalculoOcupacion, ExtractorGraficas
from apps.etl.loaders import load_ficha_semanal
from apps.etl.transformers import transform_graficas, transform_ocupacion


class DashboardViewSet(viewsets.ViewSet):
    """
    GET /api/dashboard/resumen/
    """

    @action(detail=False, methods=["get"], url_path="resumen")
    def resumen(self, request):
        tiempo = DimTiempo.objects.order_by("-fecha_inicio").first()
        if not tiempo:
            return Response(
                {"tiempo": None, "ocupacion": {"camas_disponibles": 0, "camas_ocupadas": 0, "ocupacion_pct": "0.000"}, "avisos": {"total": 0}},
                status=status.HTTP_200_OK,
            )

        qs_ocu = FactOcupacionSemanal.objects.filter(tiempo=tiempo)
        agg = qs_ocu.aggregate(
            camas_disponibles=Sum("camas_disponibles"),
            camas_ocupadas=Sum("camas_ocupadas"),
        )
        disp = int(agg["camas_disponibles"] or 0)
        ocup = int(agg["camas_ocupadas"] or 0)
        pct = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")

        total_avisos = FactAvisosSemanal.objects.filter(tiempo=tiempo).aggregate(total=Sum("cantidad"))["total"] or 0

        payload = {
            "tiempo": sz.DimTiempoSerializer(tiempo).data,
            "ocupacion": {"camas_disponibles": disp, "camas_ocupadas": ocup, "ocupacion_pct": f"{pct.quantize(Decimal('0.001'))}"},
            "avisos": {"total": int(total_avisos)},
        }
        return Response(payload, status=status.HTTP_200_OK)


class OcupacionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    GET /api/ocupacion/
    GET /api/ocupacion/{id}/
    """

    serializer_class = sz.OcupacionListSerializer

    def get_queryset(self):
        qs = (
            FactOcupacionSemanal.objects.select_related("tiempo", "servicio", "subservicio", "hoja_version")
            .order_by("-tiempo__fecha_inicio", "servicio__nombre")
        )

        year = self.request.query_params.get("year")
        semana_iso = self.request.query_params.get("semana_iso")
        servicio_id = self.request.query_params.get("servicio_id")
        subservicio_id = self.request.query_params.get("subservicio_id")
        q = (self.request.query_params.get("q") or "").strip()

        if year:
            qs = qs.filter(tiempo__year=year)
        if semana_iso:
            qs = qs.filter(tiempo__semana_iso=semana_iso)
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

        year = request.query_params.get("year")
        semana_iso = request.query_params.get("semana_iso")
        if year:
            qs = qs.filter(tiempo__year=year)
        if semana_iso:
            qs = qs.filter(tiempo__semana_iso=semana_iso)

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
        grafico = DimGrafico.objects.filter(codigo=codigo).first()
        if not grafico:
            return Response({"detail": "Gráfico no encontrado"}, status=status.HTTP_404_NOT_FOUND)

        # Si el ETL persistió series extraídas del Excel, se priorizan.
        cfg = grafico.config or {}
        if cfg.get("source") == "excel_charts" and isinstance(cfg.get("series"), list):
            payload = {"grafico": sz.DimGraficoSerializer(grafico).data, "series": cfg["series"]}
            return Response(sz.GraficoDatosResponseSerializer(payload).data, status=status.HTTP_200_OK)

        # Fallback: dataset genérico basado en ocupación semanal agregada.
        qs = FactOcupacionSemanal.objects.all()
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
        if "year" in data:
            qs = qs.filter(tiempo__year=data["year"])
        if "semana_iso" in data:
            qs = qs.filter(tiempo__semana_iso=data["semana_iso"])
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
        }
        return Response(sz.CargarFichaResponseSerializer(payload).data, status=status.HTTP_201_CREATED)

