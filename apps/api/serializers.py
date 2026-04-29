from __future__ import annotations

from datetime import date

from rest_framework import serializers

from apps.api.tiempo_filtros import mensaje_si_rango_fechas_invalido
from apps.core.models import (
    DimArchivo,
    DimGrafico,
    DimHojaVersion,
    DimOrigenAviso,
    DimServicio,
    DimSubservicio,
    DimTiempo,
    FactAvisosSemanal,
    FactOcupacionSemanal,
)


class DimArchivoSerializer(serializers.ModelSerializer):
    class Meta:
        model = DimArchivo
        fields = ["id", "nombre_original", "sha256", "cargado_en", "metadata"]


class DimTiempoSerializer(serializers.ModelSerializer):
    class Meta:
        model = DimTiempo
        fields = ["id", "year", "semana_iso", "fecha_inicio", "fecha_fin", "metadata"]


class SheetVersionSerializer(serializers.ModelSerializer):
    archivo = DimArchivoSerializer(read_only=True)

    class Meta:
        model = DimHojaVersion
        fields = [
            "id",
            "archivo",
            "nombre_hoja",
            "version",
            "hoja_sha256",
            "es_vigente",
            "cargado_en",
        ]
        read_only_fields = ["id", "cargado_en"]


class OcupacionListSerializer(serializers.ModelSerializer):
    tiempo = DimTiempoSerializer(read_only=True)
    servicio_nombre = serializers.CharField(source="servicio.nombre", read_only=True)
    servicio_codigo = serializers.CharField(source="servicio.codigo", read_only=True)
    subservicio_nombre = serializers.CharField(source="subservicio.nombre", read_only=True)
    subservicio_codigo = serializers.CharField(source="subservicio.codigo", read_only=True)

    class Meta:
        model = FactOcupacionSemanal
        fields = [
            "id",
            "tiempo",
            "servicio",
            "servicio_codigo",
            "servicio_nombre",
            "subservicio",
            "subservicio_codigo",
            "subservicio_nombre",
            "camas_disponibles",
            "camas_ocupadas",
            "ocupacion_pct",
            "hoja_version",
        ]


class AvisosPorOrigenRowSerializer(serializers.Serializer):
    origen_id = serializers.UUIDField()
    origen_codigo = serializers.CharField()
    origen_nombre = serializers.CharField()
    cantidad = serializers.IntegerField()


class DimGraficoSerializer(serializers.ModelSerializer):
    class Meta:
        model = DimGrafico
        fields = ["id", "codigo", "nombre", "indicador", "es_activo", "config", "opciones"]


class GraficoDatosPointSerializer(serializers.Serializer):
    x = serializers.CharField()
    y = serializers.DecimalField(max_digits=10, decimal_places=3)


class GraficoDatosSerieSerializer(serializers.Serializer):
    label = serializers.CharField()
    data = GraficoDatosPointSerializer(many=True)


class GraficoDatosResponseSerializer(serializers.Serializer):
    grafico = DimGraficoSerializer()
    series = GraficoDatosSerieSerializer(many=True)
    tiempo = DimTiempoSerializer(required=False, allow_null=True)


class DashboardResumenSerializer(serializers.Serializer):
    tiempo = DimTiempoSerializer()
    ocupacion = serializers.DictField()
    avisos = serializers.DictField()


class SimulacionCalcularRequestSerializer(serializers.Serializer):
    year = serializers.IntegerField(min_value=1900, max_value=2100, required=False)
    semana_iso = serializers.IntegerField(min_value=1, max_value=53, required=False)
    fecha_desde = serializers.DateField(required=False)
    fecha_hasta = serializers.DateField(required=False)
    servicio_id = serializers.UUIDField(required=False)
    subservicio_id = serializers.UUIDField(required=False)

    delta_camas_disponibles = serializers.IntegerField(required=False, default=0)
    delta_camas_ocupadas = serializers.IntegerField(required=False, default=0)

    def validate(self, attrs: dict) -> dict:
        msg = mensaje_si_rango_fechas_invalido(attrs.get("fecha_desde"), attrs.get("fecha_hasta"))
        if msg:
            raise serializers.ValidationError({"fecha_hasta": msg})
        return attrs


class SimulacionCalcularResponseRowSerializer(serializers.Serializer):
    fecha_inicio = serializers.DateField()
    camas_disponibles = serializers.IntegerField()
    camas_ocupadas = serializers.IntegerField()
    ocupacion_pct = serializers.DecimalField(max_digits=10, decimal_places=3)


class CargarFichaRequestSerializer(serializers.Serializer):
    xlsx = serializers.FileField()
    year = serializers.IntegerField(min_value=1900, max_value=2100)
    semana_iso = serializers.IntegerField(min_value=1, max_value=53)
    fecha_inicio = serializers.DateField()
    fecha_fin = serializers.DateField()


class CargarFichaResponseSerializer(serializers.Serializer):
    archivo_id = serializers.UUIDField()
    hojas_versionadas = serializers.DictField(child=serializers.UUIDField())
    inserted_ocupacion = serializers.IntegerField()
    inserted_graficos = serializers.IntegerField()
    grafico_facts_upsert = serializers.IntegerField(required=False, default=0)

