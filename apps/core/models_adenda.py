from __future__ import annotations

import uuid

from django.db import models

from . import models as core


class ServicioAviso(models.Model):
    """Catálogo de las 7 categorías de servicio de aviso (Adenda 01)."""

    servicio_aviso_id = models.AutoField(primary_key=True)
    codigo = models.CharField(max_length=50, unique=True)
    nombre = models.CharField(max_length=200)
    descripcion = models.TextField(blank=True)
    orden_visual = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "dim_servicio_aviso"
        ordering = ["orden_visual"]

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre


class Empresa(models.Model):
    TIPO_CHOICES = [
        ("OPERADORA", "Operadora"),
        ("SUBCONTRATISTA", "Subcontratista"),
        ("OPERATIVO", "Operativo (sin empresa madre)"),
        ("INTERVENTORIA", "Interventoría"),
    ]

    empresa_id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=200, unique=True)
    tipo = models.CharField(max_length=20, choices=TIPO_CHOICES)
    es_virtual = models.BooleanField(
        default=False,
        help_text="True para Subcontratistas Operativos (no aparece como empresa madre en el Excel)",
    )

    class Meta:
        db_table = "dim_empresa"
        ordering = ["nombre"]

    def __str__(self) -> str:  # pragma: no cover
        return self.nombre


class FactAvisosDetalladoSemanal(models.Model):
    aviso_det_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hoja_version = models.ForeignKey(core.DimHojaVersion, on_delete=models.PROTECT)
    tiempo = models.ForeignKey(core.DimTiempo, on_delete=models.PROTECT)
    servicio_aviso = models.ForeignKey(ServicioAviso, on_delete=models.PROTECT)

    num_registrados = models.PositiveIntegerField(default=0)
    num_atendidos = models.PositiveIntegerField(default=0)
    num_pendientes = models.PositiveIntegerField(default=0)
    pct_cierre = models.DecimalField(max_digits=6, decimal_places=4, null=True, blank=True)

    class Meta:
        db_table = "fact_avisos_detallado_semanal"
        constraints = [
            models.UniqueConstraint(fields=["hoja_version", "tiempo", "servicio_aviso"], name="uq_fact_avisos_det_sem"),
        ]
        indexes = [
            models.Index(fields=["tiempo", "servicio_aviso"]),
        ]

    def save(self, *args, **kwargs):
        if self.num_registrados:
            self.pct_cierre = self.num_atendidos / self.num_registrados
        else:
            self.pct_cierre = None
        super().save(*args, **kwargs)


class FactPersonalSemanal(models.Model):
    personal_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hoja_version = models.ForeignKey(core.DimHojaVersion, on_delete=models.PROTECT)
    tiempo = models.ForeignKey(core.DimTiempo, on_delete=models.PROTECT)
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT)

    rol_servicio = models.CharField(max_length=200)
    cantidad_trabajadores = models.PositiveIntegerField()

    class Meta:
        db_table = "fact_personal_semanal"
        indexes = [
            models.Index(fields=["tiempo", "empresa"]),
        ]


class FactAreaServicioSemanal(models.Model):
    """
    Áreas físicas por servicio PMA (código completo del Excel de la hoja 'Cálculo').
    """

    area_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hoja_version = models.ForeignKey(core.DimHojaVersion, on_delete=models.PROTECT)
    tiempo = models.ForeignKey(core.DimTiempo, on_delete=models.PROTECT)

    codigo_pma = models.CharField(max_length=64)
    nombre = models.CharField(max_length=255)
    m2_intervenidos = models.DecimalField(max_digits=10, decimal_places=2)
    pct_habilitado_default = models.DecimalField(max_digits=6, decimal_places=4, null=True, blank=True)
    pct_ocupacion_default = models.DecimalField(max_digits=6, decimal_places=4, null=True, blank=True)

    class Meta:
        db_table = "fact_area_servicio_semanal"
        constraints = [
            models.UniqueConstraint(
                fields=["hoja_version", "tiempo", "codigo_pma", "nombre"],
                name="uq_fact_area_servicio_sem",
            ),
        ]
        indexes = [
            models.Index(fields=["tiempo", "codigo_pma"]),
        ]


# === Shims para escribir/leer columnas nuevas sin tocar apps/core/models.py ===

UNIDAD_MEDIDA_CHOICES = [
    ("CAMA", "Cama"),
    ("SALA", "Sala"),
    ("CONSULTORIO", "Consultorio"),
    ("LABORATORIO", "Laboratorio"),
    ("PUESTO", "Puesto"),
    ("ANEXO", "Anexo"),
    ("CENTRAL", "Central"),
    ("NEVERA", "Nevera"),
    ("UN", "Unidad genérica"),
]


class DimServicioAdenda(models.Model):
    """
    Acceso a columnas aditivas en dim_servicio (m2_intervenidos, pct_habilitado_default)
    sin modificar el modelo original.
    """

    id = models.UUIDField(primary_key=True)
    codigo = models.CharField(max_length=64)
    nombre = models.CharField(max_length=255)
    es_activo = models.BooleanField(default=True)

    m2_intervenidos = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    pct_habilitado_default = models.DecimalField(max_digits=6, decimal_places=4, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "dim_servicio"


class DimSubservicioAdenda(models.Model):
    """
    Acceso a columna aditiva unidad_medida en dim_subservicio sin modificar modelo original.
    """

    id = models.UUIDField(primary_key=True)
    servicio_id = models.UUIDField()
    codigo = models.CharField(max_length=64)
    nombre = models.CharField(max_length=255)
    es_activo = models.BooleanField(default=True)

    unidad_medida = models.CharField(max_length=20, choices=UNIDAD_MEDIDA_CHOICES, default="UN")

    class Meta:
        managed = False
        db_table = "dim_subservicio"

