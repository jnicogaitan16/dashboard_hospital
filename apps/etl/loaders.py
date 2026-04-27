from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from django.db import transaction

from apps.core import models as dw
from apps.etl.transformers import GraficoTransformed, OcupacionTransformed


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class LoadResult:
    archivo_id: str
    hojas_versionadas: dict[str, str]
    inserted_ocupacion: int
    inserted_graficos: int


def _next_version(archivo: dw.DimArchivo, nombre_hoja: str) -> int:
    last = (
        dw.DimHojaVersion.objects.filter(archivo=archivo, nombre_hoja=nombre_hoja)
        .order_by("-version")
        .values_list("version", flat=True)
        .first()
    )
    return int(last or 0) + 1


@transaction.atomic
def load_ficha_semanal(
    *,
    xlsx_path: str,
    year: int,
    semana_iso: int,
    fecha_inicio: date,
    fecha_fin: date,
    sheet_hashes: dict[str, str],
    ocupacion_rows: list[OcupacionTransformed],
    graficas_rows: list[GraficoTransformed],
) -> LoadResult:
    """
    Carga atómica:
    - Hash SHA-256 del archivo
    - Versionamiento de hojas (DimHojaVersion + es_vigente)
    - bulk_create dimensiones/hechos
    """

    file_sha = sha256_file(xlsx_path)
    nombre_original = Path(xlsx_path).name

    archivo, _ = dw.DimArchivo.objects.get_or_create(
        sha256=file_sha,
        defaults={"nombre_original": nombre_original, "metadata": {}},
    )

    tiempo, _ = dw.DimTiempo.objects.get_or_create(
        year=year,
        semana_iso=semana_iso,
        defaults={"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin},
    )

    hojas_versionadas: dict[str, str] = {}
    hoja_objs: dict[str, dw.DimHojaVersion] = {}

    # Versionamiento por hoja (si cambia hash o si no existe)
    for sheet_name, sheet_sha in sheet_hashes.items():
        vigente = dw.DimHojaVersion.objects.filter(archivo=archivo, nombre_hoja=sheet_name, es_vigente=True).first()
        if vigente and vigente.hoja_sha256 == sheet_sha:
            hoja_objs[sheet_name] = vigente
            hojas_versionadas[sheet_name] = str(vigente.id)
            continue

        if vigente:
            dw.DimHojaVersion.objects.filter(pk=vigente.pk).update(es_vigente=False)

        hv = dw.DimHojaVersion.objects.create(
            archivo=archivo,
            nombre_hoja=sheet_name,
            version=_next_version(archivo, sheet_name),
            hoja_sha256=sheet_sha,
            es_vigente=True,
        )
        hoja_objs[sheet_name] = hv
        hojas_versionadas[sheet_name] = str(hv.id)

    # DimServicio / DimSubservicio
    servicios_by_code = {s.codigo: s for s in dw.DimServicio.objects.filter(codigo__in={r.codigo_servicio for r in ocupacion_rows if r.codigo_servicio})}
    new_servicios = []
    for r in ocupacion_rows:
        if not r.codigo_servicio:
            continue
        if r.codigo_servicio not in servicios_by_code:
            new_servicios.append(dw.DimServicio(codigo=r.codigo_servicio, nombre=r.nombre_servicio or r.codigo_servicio, es_activo=True))
            servicios_by_code[r.codigo_servicio] = None  # placeholder
    if new_servicios:
        dw.DimServicio.objects.bulk_create(new_servicios, ignore_conflicts=True)
        servicios_by_code = {s.codigo: s for s in dw.DimServicio.objects.filter(codigo__in={r.codigo_servicio for r in ocupacion_rows if r.codigo_servicio})}

    sub_keys = {(r.codigo_servicio, r.codigo_subservicio) for r in ocupacion_rows if r.codigo_servicio and r.codigo_subservicio}
    existing_sub = {
        (ss.servicio.codigo, ss.codigo): ss
        for ss in dw.DimSubservicio.objects.select_related("servicio").filter(
            servicio__codigo__in={k[0] for k in sub_keys},
            codigo__in={k[1] for k in sub_keys},
        )
    }
    new_sub = []
    for r in ocupacion_rows:
        if not r.codigo_servicio or not r.codigo_subservicio:
            continue
        key = (r.codigo_servicio, r.codigo_subservicio)
        if key in existing_sub:
            continue
        servicio = servicios_by_code[r.codigo_servicio]
        new_sub.append(
            dw.DimSubservicio(
                servicio=servicio,
                codigo=r.codigo_subservicio,
                nombre=r.nombre_subservicio or r.codigo_subservicio,
                es_activo=True,
            )
        )
    if new_sub:
        dw.DimSubservicio.objects.bulk_create(new_sub, ignore_conflicts=True)
        existing_sub = {
            (ss.servicio.codigo, ss.codigo): ss
            for ss in dw.DimSubservicio.objects.select_related("servicio").filter(
                servicio__codigo__in={k[0] for k in sub_keys},
                codigo__in={k[1] for k in sub_keys},
            )
        }

    # Facts (ocupación): por ahora asociamos a hoja "Cálculo Ocupación" si existe, si no a cualquiera vigente.
    hv_ocu = hoja_objs.get("Cálculo Ocupación") or next(iter(hoja_objs.values()))
    fact_ocu = []
    for r in ocupacion_rows:
        servicio = servicios_by_code.get(r.codigo_servicio)
        if servicio is None:
            continue
        sub = existing_sub.get((r.codigo_servicio, r.codigo_subservicio))
        fact_ocu.append(
            dw.FactOcupacionSemanal(
                hoja_version=hv_ocu,
                tiempo=tiempo,
                servicio=servicio,
                subservicio=sub,
                camas_disponibles=r.camas_disponibles,
                camas_ocupadas=r.camas_ocupadas,
                ocupacion_pct=r.ocupacion_pct,
            )
        )
    if fact_ocu:
        dw.FactOcupacionSemanal.objects.bulk_create(fact_ocu, batch_size=500)

    # DimGrafico (config JSON): creamos/actualizamos por título como "codigo" normalizado.
    inserted_graficos = 0
    if graficas_rows:
        def _code_base_from_title(t: str) -> str:
            t = (t or "").strip().lower()
            t = "".join(ch if ch.isalnum() else "_" for ch in t)
            t = "_".join([p for p in t.split("_") if p])
            return t[:64] or "sin_titulo"

        # Evitar colisiones cuando el Excel tiene 2 charts con el mismo título
        # (p.ej. UCI vista 1 / vista 2). Se diferencia por orden de aparición.
        title_to_indices: dict[str, list[int]] = {}
        for r in graficas_rows:
            title_to_indices.setdefault(r.chart_title, []).append(int(r.chart_index))
        for t in list(title_to_indices.keys()):
            title_to_indices[t] = sorted(set(title_to_indices[t]))

        def code_from_title_and_index(title: str, chart_index: int) -> str:
            base = _code_base_from_title(title)
            indices = title_to_indices.get(title) or [chart_index]
            if len(indices) <= 1:
                return base
            rank = indices.index(chart_index) + 1 if chart_index in indices else 1
            if rank == 1:
                return base
            suffix = f"_vista_{rank}"
            return (base[: max(1, 64 - len(suffix))] + suffix)[:64]

        codes = {code_from_title_and_index(r.chart_title, int(r.chart_index)) for r in graficas_rows}
        existing = {g.codigo: g for g in dw.DimGrafico.objects.filter(codigo__in=codes)}

        new_g = []
        for c in sorted(codes):
            if c not in existing:
                new_g.append(dw.DimGrafico(codigo=c, nombre=c, es_activo=True, config={}, opciones={}))
        if new_g:
            dw.DimGrafico.objects.bulk_create(new_g, ignore_conflicts=True)
            inserted_graficos = len(new_g)

        # Persistir datos tabulares extraídos en config (por gráfico/serie/categoría)
        graficos = {g.codigo: g for g in dw.DimGrafico.objects.filter(codigo__in=codes)}

        grouped: dict[str, dict[str, list[dict[str, object]]]] = {}
        for r in graficas_rows:
            code = code_from_title_and_index(r.chart_title, int(r.chart_index))
            serie = (r.serie_name or "Serie").strip()
            grouped.setdefault(code, {}).setdefault(serie, []).append(
                {"x": (r.categoria or "").strip(), "y": (None if r.valor is None else float(r.valor))}
            )

        to_update = []
        for code, series_map in grouped.items():
            g = graficos.get(code)
            if not g:
                continue
            series = [{"label": label, "data": data} for label, data in series_map.items()]
            g.config = {**(g.config or {}), "source": "excel_charts", "series": series}
            to_update.append(g)
        if to_update:
            dw.DimGrafico.objects.bulk_update(to_update, ["config"])

    return LoadResult(
        archivo_id=str(archivo.id),
        hojas_versionadas=hojas_versionadas,
        inserted_ocupacion=len(fact_ocu),
        inserted_graficos=inserted_graficos,
    )

