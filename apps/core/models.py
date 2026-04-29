from __future__ import annotations

import uuid

from django.db import models


class DimArchivo(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    nombre_original = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64, unique=True)
    cargado_en = models.DateTimeField(auto_now_add=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "dim_archivo"
        indexes = [
            models.Index(fields=["cargado_en"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre_original


class DimTiempo(models.Model):
    """
    Dimensión de tiempo a grano semanal (para fichas semanales).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    year = models.PositiveSmallIntegerField()
    semana_iso = models.PositiveSmallIntegerField()
    fecha_inicio = models.DateField(unique=True)
    fecha_fin = models.DateField()
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "dim_tiempo"
        constraints = [
            models.UniqueConstraint(fields=["year", "semana_iso"], name="uq_dim_tiempo_year_semana"),
        ]
        indexes = [
            models.Index(fields=["year", "semana_iso"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.year}-W{self.semana_iso:02d}"


class DimServicio(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codigo = models.CharField(max_length=64, unique=True)
    nombre = models.CharField(max_length=255)
    es_activo = models.BooleanField(default=True)

    class Meta:
        db_table = "dim_servicio"
        indexes = [
            models.Index(fields=["es_activo", "nombre"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre


class DimSubservicio(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    servicio = models.ForeignKey(DimServicio, on_delete=models.PROTECT, related_name="subservicios")
    codigo = models.CharField(max_length=64)
    nombre = models.CharField(max_length=255)
    es_activo = models.BooleanField(default=True)

    class Meta:
        db_table = "dim_subservicio"
        constraints = [
            models.UniqueConstraint(fields=["servicio", "codigo"], name="uq_dim_subservicio_servicio_codigo"),
        ]
        indexes = [
            models.Index(fields=["es_activo", "nombre"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre


class DimOrigenAviso(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codigo = models.CharField(max_length=64, unique=True)
    nombre = models.CharField(max_length=255)

    class Meta:
        db_table = "dim_origen_aviso"

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre


class DimIndicador(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codigo = models.CharField(max_length=64, unique=True)
    nombre = models.CharField(max_length=255)
    unidad = models.CharField(max_length=64, blank=True, default="")
    definicion = models.TextField(blank=True, default="")

    class Meta:
        db_table = "dim_indicador"

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre


class DimHojaVersion(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    archivo = models.ForeignKey(DimArchivo, on_delete=models.PROTECT, related_name="hojas_version")
    nombre_hoja = models.CharField(max_length=128)
    version = models.PositiveIntegerField()
    hoja_sha256 = models.CharField(max_length=64)
    es_vigente = models.BooleanField(default=True)
    cargado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "dim_hoja_version"
        constraints = [
            models.UniqueConstraint(fields=["archivo", "nombre_hoja", "version"], name="uq_hoja_version_archivo_hoja_version"),
            models.UniqueConstraint(fields=["archivo", "nombre_hoja", "hoja_sha256"], name="uq_hoja_version_archivo_hoja_hash"),
            models.UniqueConstraint(
                fields=["archivo", "nombre_hoja"],
                condition=models.Q(es_vigente=True),
                name="uq_hoja_version_vigente_unica",
            ),
        ]
        indexes = [
            models.Index(fields=["nombre_hoja", "cargado_en"]),
            models.Index(fields=["es_vigente"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.nombre_hoja} v{self.version}"


class StgHojaCeldas(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    hoja_version = models.ForeignKey(DimHojaVersion, on_delete=models.PROTECT, related_name="stg_celdas")
    fila = models.PositiveIntegerField()
    columna = models.PositiveIntegerField()

    valor_texto = models.TextField(blank=True, default="")
    valor_numero = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    valor_fecha = models.DateField(null=True, blank=True)
    valor_json = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "stg_hoja_celdas"
        constraints = [
            models.UniqueConstraint(fields=["hoja_version", "fila", "columna"], name="uq_stg_hoja_celda_posicion"),
        ]
        indexes = [
            models.Index(fields=["hoja_version", "fila"]),
        ]


class FactOcupacionSemanal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    hoja_version = models.ForeignKey(DimHojaVersion, on_delete=models.PROTECT, related_name="fact_ocupacion_semanal")
    tiempo = models.ForeignKey(DimTiempo, on_delete=models.PROTECT, related_name="fact_ocupacion_semanal")
    servicio = models.ForeignKey(DimServicio, on_delete=models.PROTECT, related_name="fact_ocupacion_semanal")
    subservicio = models.ForeignKey(DimSubservicio, on_delete=models.PROTECT, null=True, blank=True, related_name="fact_ocupacion_semanal")

    camas_disponibles = models.PositiveIntegerField()
    camas_ocupadas = models.PositiveIntegerField()
    ocupacion_pct = models.DecimalField(max_digits=6, decimal_places=3)

    class Meta:
        db_table = "fact_ocupacion_semanal"
        constraints = [
            models.CheckConstraint(
                check=models.Q(camas_ocupadas__lte=models.F("camas_disponibles")),
                name="ck_fact_ocupacion_ocupadas_lte_disponibles",
            ),
        ]
        indexes = [
            models.Index(fields=["tiempo", "servicio"]),
            models.Index(fields=["hoja_version", "tiempo"]),
        ]


class FactAvisosSemanal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    hoja_version = models.ForeignKey(DimHojaVersion, on_delete=models.PROTECT, related_name="fact_avisos_semanal")
    tiempo = models.ForeignKey(DimTiempo, on_delete=models.PROTECT, related_name="fact_avisos_semanal")
    servicio = models.ForeignKey(DimServicio, on_delete=models.PROTECT, related_name="fact_avisos_semanal")
    subservicio = models.ForeignKey(DimSubservicio, on_delete=models.PROTECT, null=True, blank=True, related_name="fact_avisos_semanal")
    origen_aviso = models.ForeignKey(DimOrigenAviso, on_delete=models.PROTECT, related_name="fact_avisos_semanal")

    cantidad = models.PositiveIntegerField()

    class Meta:
        db_table = "fact_avisos_semanal"
        indexes = [
            models.Index(fields=["tiempo", "servicio", "origen_aviso"]),
            models.Index(fields=["hoja_version", "tiempo"]),
        ]


class DimGrafico(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codigo = models.CharField(max_length=64, unique=True)
    nombre = models.CharField(max_length=255)
    indicador = models.ForeignKey(DimIndicador, on_delete=models.PROTECT, null=True, blank=True, related_name="graficos")
    es_activo = models.BooleanField(default=True)

    config = models.JSONField(default=dict, blank=True)
    opciones = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "dim_grafico"
        indexes = [
            models.Index(fields=["es_activo", "nombre"]),
        ]


class FactGraficoSemanal(models.Model):
    """
    Snapshot de series del Excel (GRAFICAS) por semana y por gráfico.

    ``DimGrafico`` es catálogo estable (código/nombre); este hecho guarda el
    ``config`` (series, excel_chart, source) de cada carga para poder filtrar
    por ``DimTiempo`` sin sobrescribir la historia al subir otra ficha.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tiempo = models.ForeignKey(DimTiempo, on_delete=models.PROTECT, related_name="fact_grafico_semanal")
    grafico = models.ForeignKey(DimGrafico, on_delete=models.PROTECT, related_name="fact_grafico_semanal")
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "fact_grafico_semanal"
        constraints = [
            models.UniqueConstraint(fields=["tiempo", "grafico"], name="uq_fact_grafico_semanal_tiempo_grafico"),
        ]
        indexes = [
            models.Index(fields=["tiempo", "grafico"]),
            models.Index(fields=["grafico", "tiempo"]),
        ]
