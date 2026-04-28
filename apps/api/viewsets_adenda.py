from __future__ import annotations

from decimal import Decimal

from django.db.models import Sum
from rest_framework import status, viewsets
from rest_framework.response import Response

from apps.api.tiempo_filtros import mensaje_si_rango_fechas_invalido, tiempos_en_rango
from apps.core import models as core
from apps.core.models_adenda import Empresa, FactAreaServicioSemanal, FactAvisosDetalladoSemanal, FactPersonalSemanal, ServicioAviso


def _pct_cierre(num_atendidos: int, num_registrados: int) -> float | None:
    if not num_registrados:
        return None
    return float((Decimal(num_atendidos) / Decimal(num_registrados)).quantize(Decimal("0.0001")))


def _tiempo_ref_desde_queryparams(request) -> core.DimTiempo | None:
    fd = request.query_params.get("fecha_desde")
    fh = request.query_params.get("fecha_hasta")
    msg = mensaje_si_rango_fechas_invalido(fd, fh)
    if msg:
        raise ValueError(msg)
    tiempos = tiempos_en_rango(fd, fh)
    if tiempos.exists():
        return tiempos.order_by("fecha_inicio").last()
    return core.DimTiempo.objects.order_by("-fecha_inicio").first()


class AvisosDetalladoViewSet(viewsets.ViewSet):
    """
    GET /api/avisos/detallado/
    """

    def list(self, request):
        try:
            tiempo = _tiempo_ref_desde_queryparams(request)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if not tiempo:
            return Response({"periodo": None, "items": []}, status=status.HTTP_200_OK)

        qs = (
            FactAvisosDetalladoSemanal.objects.select_related("servicio_aviso")
            .filter(tiempo=tiempo)
            .order_by("servicio_aviso__orden_visual", "servicio_aviso__codigo")
        )

        items = []
        for r in qs:
            items.append(
                {
                    "codigo": r.servicio_aviso.codigo,
                    "nombre": r.servicio_aviso.nombre,
                    "registrados": int(r.num_registrados),
                    "atendidos": int(r.num_atendidos),
                    "pendientes": int(r.num_pendientes),
                    "pct_cierre": _pct_cierre(int(r.num_atendidos), int(r.num_registrados)),
                }
            )

        return Response(
            {
                "periodo": {"inicio": str(tiempo.fecha_inicio), "fin": str(tiempo.fecha_fin)},
                "items": items,
            },
            status=status.HTTP_200_OK,
        )


class AvisosDetalladoResumenViewSet(viewsets.ViewSet):
    """
    GET /api/avisos/detallado/resumen/
    """

    def list(self, request):
        try:
            tiempo = _tiempo_ref_desde_queryparams(request)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if not tiempo:
            return Response({}, status=status.HTTP_200_OK)

        agg = FactAvisosDetalladoSemanal.objects.filter(tiempo=tiempo).aggregate(
            total_registrados=Sum("num_registrados"),
            total_atendidos=Sum("num_atendidos"),
            total_pendientes=Sum("num_pendientes"),
        )
        total_reg = int(agg["total_registrados"] or 0)
        total_aten = int(agg["total_atendidos"] or 0)
        total_pend = int(agg["total_pendientes"] or 0)
        pct_global = _pct_cierre(total_aten, total_reg)

        mayor = (
            FactAvisosDetalladoSemanal.objects.select_related("servicio_aviso")
            .filter(tiempo=tiempo)
            .order_by("-num_pendientes")
            .first()
        )
        mayor_obj = None
        if mayor:
            mayor_obj = {"codigo": mayor.servicio_aviso.codigo, "nombre": mayor.servicio_aviso.nombre, "pendientes": int(mayor.num_pendientes)}

        semaforo = "verde" if total_pend < 10 else ("amarillo" if total_pend <= 30 else "rojo")

        return Response(
            {
                "total_registrados": total_reg,
                "total_atendidos": total_aten,
                "total_pendientes": total_pend,
                "pct_cierre_global": pct_global,
                "servicio_mayor_pendientes": mayor_obj,
                "semaforo_pendientes": semaforo,
            },
            status=status.HTTP_200_OK,
        )


class PersonalPorEmpresaViewSet(viewsets.ViewSet):
    """
    GET /api/personal/por-empresa/
    """

    def list(self, request):
        try:
            tiempo = _tiempo_ref_desde_queryparams(request)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if not tiempo:
            return Response({"total_trabajadores": 0, "items": [], "agregados_por_tipo": {}}, status=status.HTTP_200_OK)

        total = int(FactPersonalSemanal.objects.filter(tiempo=tiempo).aggregate(t=Sum("cantidad_trabajadores"))["t"] or 0)

        items = []
        agregados_por_tipo: dict[str, int] = {}

        for e in Empresa.objects.all().order_by("nombre"):
            qs = FactPersonalSemanal.objects.filter(tiempo=tiempo, empresa=e)
            cnt = int(qs.aggregate(t=Sum("cantidad_trabajadores"))["t"] or 0)
            if cnt <= 0:
                continue
            roles = list(qs.values_list("rol_servicio", flat=True).distinct())
            rol = roles[0] if len(roles) == 1 else "(múltiple)"
            items.append({"empresa": e.nombre, "tipo": e.tipo, "cantidad": cnt, "rol": rol})
            agregados_por_tipo[e.tipo] = agregados_por_tipo.get(e.tipo, 0) + cnt

        return Response(
            {
                "total_trabajadores": total,
                "items": sorted(items, key=lambda x: x["cantidad"], reverse=True),
                "agregados_por_tipo": agregados_por_tipo,
            },
            status=status.HTTP_200_OK,
        )


class EficienciaViewSet(viewsets.ViewSet):
    """
    GET /api/eficiencia/
    """

    def list(self, request):
        try:
            tiempo = _tiempo_ref_desde_queryparams(request)
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if not tiempo:
            return Response({"kpis": {}, "top_servicios_por_area": []}, status=status.HTTP_200_OK)

        agg_avisos = FactAvisosDetalladoSemanal.objects.filter(tiempo=tiempo).aggregate(
            atendidos=Sum("num_atendidos"),
            registrados=Sum("num_registrados"),
        )
        total_atendidos = int(agg_avisos["atendidos"] or 0)
        total_registrados = int(agg_avisos["registrados"] or 0)
        total_trabajadores = int(
            FactPersonalSemanal.objects.filter(tiempo=tiempo).aggregate(t=Sum("cantidad_trabajadores"))["t"] or 0
        )

        avisos_atendidos_por_trabajador = (
            float(Decimal(total_atendidos) / Decimal(total_trabajadores)) if total_trabajadores else 0.0
        )
        avisos_registrados_por_trabajador = (
            float(Decimal(total_registrados) / Decimal(total_trabajadores)) if total_trabajadores else 0.0
        )

        m2_total = FactAreaServicioSemanal.objects.filter(tiempo=tiempo).aggregate(t=Sum("m2_intervenidos"))["t"] or Decimal("0")
        m2_total_f = float(m2_total)

        # Ocupación ponderada por m² usando el % ocupación de la hoja "Cálculo" (col D).
        num = Decimal("0")
        den = Decimal("0")
        for r in FactAreaServicioSemanal.objects.filter(tiempo=tiempo).exclude(pct_ocupacion_default__isnull=True):
            pct = Decimal(str(r.pct_ocupacion_default)) / Decimal("100")
            num += Decimal(str(r.m2_intervenidos)) * pct
            den += Decimal(str(r.m2_intervenidos))
        ocup_ponderada = float((num / den).quantize(Decimal("0.0001"))) if den > 0 else 0.0

        m2_por_trabajador = float((Decimal(str(m2_total_f)) / Decimal(total_trabajadores)).quantize(Decimal("0.01"))) if total_trabajadores else 0.0

        top = list(
            FactAreaServicioSemanal.objects.filter(tiempo=tiempo)
            .order_by("-m2_intervenidos")
            .values("codigo_pma", "nombre", "m2_intervenidos")[:5]
        )
        top_out = [{"codigo": t["codigo_pma"], "nombre": t["nombre"], "m2": float(t["m2_intervenidos"])} for t in top]

        return Response(
            {
                "kpis": {
                    "avisos_atendidos_por_trabajador": float(Decimal(str(avisos_atendidos_por_trabajador)).quantize(Decimal("0.0001"))),
                    "avisos_registrados_por_trabajador": float(
                        Decimal(str(avisos_registrados_por_trabajador)).quantize(Decimal("0.0001"))
                    ),
                    "m2_total_pma": float(Decimal(str(m2_total_f)).quantize(Decimal("0.01"))),
                    "ocupacion_ponderada_por_m2": ocup_ponderada,
                    "m2_por_trabajador_operativo": m2_por_trabajador,
                },
                "top_servicios_por_area": top_out,
            },
            status=status.HTTP_200_OK,
        )

