"""Loader de la adenda 01: persiste avisos detallados, personal y áreas."""

from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from openpyxl.workbook.workbook import Workbook

from apps.core import models as core
from apps.core.models_adenda import (
    DimSubservicioAdenda,
    Empresa,
    FactAreaServicioSemanal,
    FactAvisosDetalladoSemanal,
    FactPersonalSemanal,
    ServicioAviso,
)
from apps.etl.extractor_avisos_ficha import ExtractorAvisosFicha
from apps.etl.extractor_calculo_areas import ExtractorCalculoAreas
from apps.etl.extractor_personal_ficha import ExtractorPersonalFicha


SERVICIOS_AVISO_CANONICOS = [
    ("servicios_generales", "Servicios Generales", 1),
    ("mantenimiento_obras", "Mantenimiento de Obras", 2),
    ("equipamiento_hospitalario", "Equipamiento Hospitalario", 3),
    ("cco", "CCO", 4),
    ("limpieza_desinfeccion", "Limpieza y Desinfección", 5),
    ("seguridad_vigilancia", "Seguridad y Vigilancia", 6),
    ("mantenimiento_tic", "Mantenimiento TIC", 7),
]

EMPRESAS_CANONICAS = [
    ("Promotora Hospital de Bosa", "OPERADORA", False),
    ("Estatal de Seguridad", "SUBCONTRATISTA", False),
    ("Norde", "SUBCONTRATISTA", False),
    ("Subcontratistas Operativos", "OPERATIVO", True),
    ("Rolopom", "SUBCONTRATISTA", False),
    ("Electro TEC", "SUBCONTRATISTA", False),
    ("Consorcio Hospital Bosa 08", "INTERVENTORIA", False),
]


@transaction.atomic
def cargar_adenda(
    workbook: Workbook,
    *,
    hoja_version_ficha: core.DimHojaVersion,
    hoja_version_calculo: core.DimHojaVersion,
    tiempo: core.DimTiempo,
) -> None:
    # Catálogos base
    for codigo, nombre, orden in SERVICIOS_AVISO_CANONICOS:
        ServicioAviso.objects.get_or_create(
            codigo=codigo,
            defaults={"nombre": nombre, "orden_visual": orden},
        )
    for nombre, tipo, es_virtual in EMPRESAS_CANONICAS:
        Empresa.objects.get_or_create(
            nombre=nombre,
            defaults={"tipo": tipo, "es_virtual": es_virtual},
        )

    # === AVISOS DETALLADOS ===
    extractor_av = ExtractorAvisosFicha(workbook)
    avisos = extractor_av.extraer()
    for av in avisos:
        servicio_av = ServicioAviso.objects.get(codigo=av.codigo_servicio_aviso)
        FactAvisosDetalladoSemanal.objects.update_or_create(
            hoja_version=hoja_version_ficha,
            tiempo=tiempo,
            servicio_aviso=servicio_av,
            defaults={
                "num_registrados": av.num_registrados or 0,
                "num_atendidos": av.num_atendidos or 0,
                "num_pendientes": av.num_pendientes or 0,
            },
        )

    # === PERSONAL ===
    # Re-carga por semana: limpiar facts del periodo para hoja_version_ficha.
    FactPersonalSemanal.objects.filter(hoja_version=hoja_version_ficha, tiempo=tiempo).delete()

    extractor_pe = ExtractorPersonalFicha(workbook)
    personal = extractor_pe.extraer()
    for p in personal:
        empresa = Empresa.objects.filter(nombre=p.empresa_canonica).first()
        if empresa is None:
            # Si hubiera un nombre fuera de los canónicos, lo registramos como SUBCONTRATISTA.
            empresa = Empresa.objects.create(nombre=p.empresa_canonica, tipo="SUBCONTRATISTA", es_virtual=False)
        FactPersonalSemanal.objects.create(
            hoja_version=hoja_version_ficha,
            tiempo=tiempo,
            empresa=empresa,
            rol_servicio=p.rol_servicio,
            cantidad_trabajadores=p.cantidad,
        )

    # === ÁREAS Y UNIDADES ===
    extractor_ar = ExtractorCalculoAreas(workbook)
    FactAreaServicioSemanal.objects.filter(hoja_version=hoja_version_calculo, tiempo=tiempo).delete()
    areas = extractor_ar.extraer_areas()
    to_create = []
    for area in areas:
        to_create.append(
            FactAreaServicioSemanal(
                hoja_version=hoja_version_calculo,
                tiempo=tiempo,
                codigo_pma=area.codigo,
                nombre=area.nombre,
                m2_intervenidos=Decimal(str(area.m2_intervenidos)).quantize(Decimal("0.01")),
                pct_habilitado_default=(
                    None
                    if area.pct_habilitado is None
                    else Decimal(str(area.pct_habilitado)).quantize(Decimal("0.0001"))
                ),
                pct_ocupacion_default=(
                    None
                    if area.pct_ocupacion is None
                    else Decimal(str(area.pct_ocupacion)).quantize(Decimal("0.0001"))
                ),
            )
        )
    if to_create:
        FactAreaServicioSemanal.objects.bulk_create(to_create, batch_size=200)

    # Unidades de medida: actualiza dim_subservicio por match de (servicio.codigo, nombre)
    servicios_by_codigo = {s.codigo: str(s.id) for s in core.DimServicio.objects.all()}
    for sub in extractor_ar.extraer_subservicios():
        if not sub.codigo_servicio_padre:
            continue
        servicio_id = servicios_by_codigo.get(sub.codigo_servicio_padre)
        if not servicio_id:
            continue
        DimSubservicioAdenda.objects.filter(servicio_id=servicio_id, nombre=sub.nombre).update(unidad_medida=sub.unidad_medida)

