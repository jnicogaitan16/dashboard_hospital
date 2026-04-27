from __future__ import annotations

from datetime import date

from django.db.models import QuerySet

from apps.core.models import DimTiempo

MENSAJE_RANGO_FECHAS_INVALIDO = (
    "Rango de fechas no válido: la fecha «Hasta» debe ser igual o posterior a «Desde»."
)


def mensaje_si_rango_fechas_invalido(fecha_desde: date | None, fecha_hasta: date | None) -> str | None:
    """Si ambas fechas existen y desde > hasta, devuelve mensaje para API/UI; si no, None."""
    if fecha_desde is not None and fecha_hasta is not None and fecha_desde > fecha_hasta:
        return MENSAJE_RANGO_FECHAS_INVALIDO
    return None


def parse_fecha_param(raw: str | None) -> date | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def tiempos_en_rango(fecha_desde: date | None, fecha_hasta: date | None) -> QuerySet[DimTiempo]:
    """
    Semanas (DimTiempo) cuyo intervalo [fecha_inicio, fecha_fin] intersecta
    el rango cerrado [fecha_desde, fecha_hasta] cuando ambos extremos existen.
    """
    qs = DimTiempo.objects.all()
    if fecha_desde is not None and fecha_hasta is not None:
        if mensaje_si_rango_fechas_invalido(fecha_desde, fecha_hasta):
            return DimTiempo.objects.none()
        return qs.filter(fecha_inicio__lte=fecha_hasta, fecha_fin__gte=fecha_desde)
    if fecha_desde is not None:
        return qs.filter(fecha_fin__gte=fecha_desde)
    if fecha_hasta is not None:
        return qs.filter(fecha_inicio__lte=fecha_hasta)
    return qs


def filtrar_facts_por_tiempos(qs: QuerySet, tiempo_ids: list) -> QuerySet:
    if not tiempo_ids:
        return qs.none()
    return qs.filter(tiempo_id__in=tiempo_ids)


def ids_tiempos_o_vacio(fecha_desde: date | None, fecha_hasta: date | None) -> list:
    return list(tiempos_en_rango(fecha_desde, fecha_hasta).values_list("pk", flat=True))
