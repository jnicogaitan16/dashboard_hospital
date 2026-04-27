from __future__ import annotations

import hashlib

from django.db.models import F, Sum
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from apps.api.serializers import (
    ETLRunSerializer,
    MetricSerializer,
    SheetVersionSerializer,
    UploadedWorkbookSerializer,
)
from apps.core.models import FactOcupacionSemanal
from apps.etl.models import ETLRun, UploadedWorkbook


class UploadedWorkbookViewSet(viewsets.ModelViewSet):
    serializer_class = UploadedWorkbookSerializer
    parser_classes = [MultiPartParser, FormParser]

    def get_queryset(self):
        return UploadedWorkbook.objects.order_by("-uploaded_at")

    def perform_create(self, serializer):
        file = serializer.validated_data["file"]
        hasher = hashlib.sha256()
        for chunk in file.chunks():
            hasher.update(chunk)
        serializer.save(uploaded_by=self.request.user, sha256=hasher.hexdigest())


class ETLRunViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ETLRunSerializer

    def get_queryset(self):
        return ETLRun.objects.select_related("workbook").order_by("-created_at")


class SheetVersionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = SheetVersionSerializer

    def get_queryset(self):
        # En Fase 0 no exponemos todavía el detalle de hojas hasta completar ETL.
        from apps.core.models import DimHojaVersion

        return DimHojaVersion.objects.order_by("-loaded_at")


class MetricViewSet(viewsets.ViewSet):
    """
    Endpoint de métricas agregadas (ocupación) para dashboard.
    """

    def list(self, request):
        qs = FactOcupacionSemanal.objects.all()

        servicio_id = request.query_params.get("servicio_id")
        if servicio_id:
            qs = qs.filter(servicio_id=servicio_id)

        qs = (
            qs.values(fecha=F("tiempo__fecha_inicio"), servicio=F("servicio__nombre"), servicio_id=F("servicio_id"))
            .annotate(
                camas_disponibles=Sum("camas_disponibles"),
                camas_ocupadas=Sum("camas_ocupadas"),
            )
            .order_by("fecha")
        )

        rows = []
        for r in qs:
            disp = int(r["camas_disponibles"] or 0)
            ocup = int(r["camas_ocupadas"] or 0)
            ocup_pct = 0 if disp <= 0 else (ocup / disp) * 100
            rows.append(
                {
                    "fecha": r["fecha"],
                    "servicio_id": r["servicio_id"],
                    "servicio": r["servicio"],
                    "camas_disponibles": disp,
                    "camas_ocupadas": ocup,
                    "ocupacion_pct": round(ocup_pct, 3),
                }
            )

        ser = MetricSerializer(rows, many=True)
        return Response(ser.data)
