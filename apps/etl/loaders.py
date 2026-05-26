from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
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
    grafico_facts_upsert: int


def _read_excel_pct_operacion_pma(xlsx_path: str) -> Decimal | None:
    """
    Celda F256 de «Cálculo Ocupación»: promedio PMA (% operación) tal como el Excel.
    Valor almacenado típicamente en escala 0..1 (formato porcentaje Excel).
    """
    from openpyxl import load_workbook

    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        if "Cálculo Ocupación" not in wb.sheetnames:
            return None
        v = wb["Cálculo Ocupación"]["F256"].value
        if v is None:
            return None
        return Decimal(str(float(v)))
    finally:
        wb.close()


def _read_excel_reps_uci_intermedios_desde_calculo(
    xlsx_path: str,
) -> dict[str, int] | None:
    """
    Lee UCI + Intermedios desde hoja `Cálculo` (consolidado de camas censables).

    En los archivos observados, los rótulos aparecen como:
    - "Cuidados intensivos adultos" (fila) y en la fila siguiente los valores:
      O = habilitadas, P = ocupadas
    - "Cuidados  intermedios adultos" (puede tener doble espacio)

    Retorna un dict con:
    - reps_uci_intens_disp / reps_uci_intens_ocup
    - reps_uci_inter_disp / reps_uci_inter_ocup
    """
    from openpyxl import load_workbook

    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        if "Cálculo" not in wb.sheetnames:
            return None
        ws = wb["Cálculo"]

        def norm(s: str) -> str:
            # Normalización fuerte: colapsa espacios, quita tildes y puntuación básica.
            import unicodedata
            s = " ".join((s or "").strip().split()).upper()
            s = unicodedata.normalize("NFKD", s)
            s = "".join(ch for ch in s if not unicodedata.combining(ch))
            # Reemplazos comunes
            s = s.replace(".", " ").replace(":", " ").replace("-", " ")
            s = " ".join(s.split())
            return s

        def as_int(v) -> int | None:
            if v is None:
                return None
            try:
                return int(float(v))
            except Exception:
                return None

        def _matches_kind(txt: str, kind: str) -> bool:
            """
            kind: 'intens' o 'inter'
            Acepta variantes (p.ej. "UCI", "Cuidados intensivos", "Intermedios", etc.)
            """
            t = norm(txt)
            if not t:
                return False
            if kind == "intens":
                return ("INTENS" in t) or ("UCI" in t and "INTERMED" not in t)
            if kind == "inter":
                return "INTERMED" in t
            return False

        def find_pair(kind: str) -> tuple[int | None, int | None] | None:
            max_r = min(int(getattr(ws, "max_row", 0) or 200), 500)
            for r in range(1, max_r + 1):
                vb_raw = str(ws.cell(row=r, column=2).value or "")   # B
                vm_raw = str(ws.cell(row=r, column=13).value or "")  # M
                if _matches_kind(vb_raw, kind) or _matches_kind(vm_raw, kind):
                    for r2 in range(r + 1, r + 5):
                        unidad = norm(str(ws.cell(row=r2, column=14).value or ""))  # N
                        if unidad != "CAMA":
                            continue
                        disp = as_int(ws.cell(row=r2, column=15).value)  # O
                        ocup = as_int(ws.cell(row=r2, column=16).value)  # P
                        if disp is not None and ocup is not None:
                            return disp, ocup
            return None

        intens = find_pair("intens")
        inter = find_pair("inter")
        if not intens or not inter:
            return None
        d1, o1 = intens
        d2, o2 = inter
        if None in (d1, o1, d2, o2):
            return None

        return {
            "reps_uci_intens_disp": int(d1),
            "reps_uci_intens_ocup": int(o1),
            "reps_uci_inter_disp": int(d2),
            "reps_uci_inter_ocup": int(o2),
        }
    finally:
        wb.close()


def _read_excel_reps_4_bloques_desde_calculo(xlsx_path: str) -> dict[str, int] | None:
    """
    Extrae los 4 bloques censables desde hoja `Cálculo`, usando columnas juntas:
    - O = Total (habilitadas)
    - P = Ocupados

    Bloques:
    - U-2.4.2. Hospitalización adultos (medicina interna): suma Unipersonales/Comunes/Aislados
    - U-2.4.4. Hospitalización adultos (cirugía): suma Unipersonales/Comunes/Aislados
    - U-2.4.8. Cuidados intensivos adultos: par directo (fila siguiente)
    - U-2.4.8. Cuidados intermedios adultos: par directo (fila siguiente)
    """
    from openpyxl import load_workbook

    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        if "Cálculo" not in wb.sheetnames:
            return None
        ws = wb["Cálculo"]

        def as_int(v) -> int | None:
            if v is None:
                return None
            try:
                return int(float(v))
            except Exception:
                return None

        def nrm(s: str) -> str:
            import unicodedata

            s = " ".join((s or "").strip().split()).upper()
            s = unicodedata.normalize("NFKD", s)
            s = "".join(ch for ch in s if not unicodedata.combining(ch))
            return s

        def is_code_cell(v) -> bool:
            t = str(v or "").strip().upper()
            return t.startswith("U-") or t.startswith("C-") or t.startswith("U+C")

        def find_row_by_code(code: str) -> int | None:
            want = code.strip().upper()
            max_r = min(int(getattr(ws, "max_row", 0) or 200), 600)
            for r in range(1, max_r + 1):
                a = str(ws.cell(row=r, column=1).value or "").strip().upper()
                if a == want:
                    return r
            return None

        def sum_cama_block(code: str) -> tuple[int, int] | None:
            r0 = find_row_by_code(code)
            if not r0:
                return None
            disp = 0
            ocup = 0
            for r in range(r0 + 1, r0 + 20):
                a = ws.cell(row=r, column=1).value
                if a and is_code_cell(a):
                    break
                unidad = nrm(str(ws.cell(row=r, column=14).value or ""))  # N
                if unidad != "CAMA":
                    continue
                d = as_int(ws.cell(row=r, column=15).value)  # O
                o = as_int(ws.cell(row=r, column=16).value)  # P
                if d is None or o is None:
                    continue
                disp += d
                ocup += o
            return (disp, ocup) if disp > 0 else None

        def find_uci_pair(kind: str) -> tuple[int, int] | None:
            max_r = min(int(getattr(ws, "max_row", 0) or 200), 700)
            for r in range(1, max_r + 1):
                a = str(ws.cell(row=r, column=1).value or "").strip().upper()
                if a != "U-2.4.8.":
                    continue
                b = nrm(str(ws.cell(row=r, column=2).value or ""))
                if kind == "intens" and ("INTENS" not in b and "UCI" not in b):
                    continue
                if kind == "inter" and "INTERMED" not in b:
                    continue
                for r2 in range(r + 1, r + 5):
                    unidad = nrm(str(ws.cell(row=r2, column=14).value or ""))  # N
                    if unidad != "CAMA":
                        continue
                    d = as_int(ws.cell(row=r2, column=15).value)  # O
                    o = as_int(ws.cell(row=r2, column=16).value)  # P
                    if d is not None and o is not None:
                        return d, o
            return None

        u242 = sum_cama_block("U-2.4.2.")
        u244 = sum_cama_block("U-2.4.4.")
        intens = find_uci_pair("intens")
        inter = find_uci_pair("inter")
        if not (u242 and u244 and intens and inter):
            return None

        return {
            "reps_u242_disp": int(u242[0]),
            "reps_u242_ocup": int(u242[1]),
            "reps_u244_disp": int(u244[0]),
            "reps_u244_ocup": int(u244[1]),
            "reps_uci_intens_disp": int(intens[0]),
            "reps_uci_intens_ocup": int(intens[1]),
            "reps_uci_inter_disp": int(inter[0]),
            "reps_uci_inter_ocup": int(inter[1]),
        }
    finally:
        wb.close()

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
        defaults={"fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin, "metadata": {}},
    )

    pct_pma = _read_excel_pct_operacion_pma(xlsx_path)
    reps_4 = _read_excel_reps_4_bloques_desde_calculo(xlsx_path)
    md = dict(tiempo.metadata or {})
    if pct_pma is not None:
        md["excel_pct_operacion_pma"] = str(pct_pma)
    if reps_4:
        md.update(reps_4)
    dw.DimTiempo.objects.filter(pk=tiempo.pk).update(
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
        metadata=md,
    )
    tiempo.refresh_from_db()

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
    # Re-carga de la misma semana: reemplazar TODOS los hechos de ocupación de ese tiempo.
    # Si no, al cambiar el Excel (nuevo sha256 -> nuevo dim_archivo) quedan filas viejas
    # asociadas a otras hoja_version y el dashboard suma todo (KPI inflado).
    dw.FactOcupacionSemanal.objects.filter(tiempo=tiempo).delete()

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
    grafico_facts_upsert = 0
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

        def _nombre_from_title_and_rank(title: str, chart_index: int) -> str:
            indices = title_to_indices.get(title) or [chart_index]
            if len(indices) <= 1:
                return title
            rank = indices.index(chart_index) + 1 if chart_index in indices else 1
            return title if rank == 1 else f"{title} (Vista {rank})"

        new_g = []
        # Creamos una entrada por código con nombre humano (título del Excel).
        # Si el gráfico tiene títulos duplicados, el nombre incluye "Vista N".
        for r in graficas_rows:
            c = code_from_title_and_index(r.chart_title, int(r.chart_index))
            if c in existing:
                continue
            if any(x.codigo == c for x in new_g):
                continue
            new_g.append(
                dw.DimGrafico(
                    codigo=c,
                    nombre=_nombre_from_title_and_rank(r.chart_title, int(r.chart_index))[:255],
                    es_activo=True,
                    config={},
                    opciones={},
                )
            )
        if new_g:
            dw.DimGrafico.objects.bulk_create(new_g, ignore_conflicts=True)
            inserted_graficos = len(new_g)

        # Persistir datos tabulares extraídos en config (por gráfico/serie/categoría)
        graficos = {g.codigo: g for g in dw.DimGrafico.objects.filter(codigo__in=codes)}

        grouped: dict[str, dict[str, list[dict[str, object]]]] = {}
        chart_meta: dict[str, dict[str, object]] = {}
        for r in graficas_rows:
            code = code_from_title_and_index(r.chart_title, int(r.chart_index))
            serie = (r.serie_name or "Serie").strip()
            grouped.setdefault(code, {}).setdefault(serie, []).append(
                {"x": (r.categoria or "").strip(), "y": (None if r.valor is None else float(r.valor))}
            )
            # Guardar metadata mínima del chart (tipo + grouping) para renderizar similar a Excel
            chart_meta.setdefault(
                code,
                {
                    "excel_chart": {
                        "kind": (r.chart_kind or "").strip(),
                        "grouping": (r.chart_grouping or "").strip(),
                    }
                },
            )

        to_update = []
        for code, series_map in grouped.items():
            g = graficos.get(code)
            if not g:
                continue
            # Heurística para que se vea "igual a Excel" (en los archivos observados):
            # - Excel está usando BarChart con 3 series, donde "%" va en eje secundario.
            # - Si el gráfico fuera LineChart, entonces sí conviene renderAs=line.
            series = []
            for label, data in series_map.items():
                lbl = (label or "").strip()
                is_pct = "%" in lbl
                kind = ((chart_meta.get(code) or {}).get("excel_chart") or {}).get("kind") or ""
                kind = str(kind)
                if is_pct:
                    render_as = "bar" if "BarChart" in kind else "line"
                    y_axis = "y1"
                else:
                    render_as = "bar" if "BarChart" in kind else "line"
                    y_axis = "y"

                # Normalizar %: Excel puede almacenar 100% como 1.0 (formato porcentaje).
                if is_pct:
                    normalized = []
                    for p in data:
                        y = p.get("y")
                        if isinstance(y, (int, float)) and 0 <= float(y) <= 1:
                            y = float(y) * 100.0
                        normalized.append({**p, "y": y})
                    data = normalized

                series.append({"label": label, "data": data, "renderAs": render_as, "yAxisID": y_axis})
            config_payload = {
                **(g.config or {}),
                "source": "excel_charts",
                "series": series,
                **(chart_meta.get(code) or {}),
            }
            g.config = config_payload

            dw.FactGraficoSemanal.objects.update_or_create(
                tiempo=tiempo,
                grafico=g,
                defaults={"config": config_payload},
            )
            grafico_facts_upsert += 1

            # Si el nombre quedó igual al código (legacy), lo corregimos al título del Excel.
            if (g.nombre or "").strip() == (g.codigo or "").strip():
                # usamos el primer row que corresponda a este code
                for r in graficas_rows:
                    if code_from_title_and_index(r.chart_title, int(r.chart_index)) == code:
                        g.nombre = _nombre_from_title_and_rank(r.chart_title, int(r.chart_index))[:255]
                        break
            to_update.append(g)
        if to_update:
            dw.DimGrafico.objects.bulk_update(to_update, ["config", "nombre"])

    return LoadResult(
        archivo_id=str(archivo.id),
        hojas_versionadas=hojas_versionadas,
        inserted_ocupacion=len(fact_ocu),
        inserted_graficos=inserted_graficos,
        grafico_facts_upsert=grafico_facts_upsert,
    )

