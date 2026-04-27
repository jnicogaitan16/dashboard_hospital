from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from openpyxl import load_workbook


# Cabeceras de bloque en columna B: U-x… (hospitalización/urgencias) y C-x… (consulta externa / ambulatorio).
FICHA_SUBSERVICIO_CODE_RE = re.compile(
    r"^U(?:\+C)?\s*-?\d+(?:\.\d+)+\.\s*$"
    r"|^U-\d+(?:\.\d+)+\.\s*$"
    r"|^C-\d+(?:\.\d+)+\.\s*$"
)


def _cell_str(v: Any) -> str:
    if v is None:
        return ""
    return str(v).strip()


def _as_number(v: Any) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = _cell_str(v)
    if not s:
        return None
    s = s.replace("%", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


@dataclass(frozen=True)
class OcupacionRow:
    codigo_subservicio: str
    nombre_subservicio: str
    habilitado: float | None
    en_operacion: float | None
    ocupacion: float | None
    porcentaje_ocupacion: float | None


class ExtractorCalculoOcupacion:
    """
    - Lee hoja "Cálculo Ocupación"
    - Detecta bloques por regex U-x… o C-x… (columna B de la ficha)
    - Extrae subservicios
    """

    sheet_name = "Cálculo Ocupación"

    def extract(self, xlsx_path: str) -> list[OcupacionRow]:
        wb = load_workbook(xlsx_path, read_only=True, data_only=True)
        if self.sheet_name not in wb.sheetnames:
            raise ValueError(f'No existe la hoja requerida "{self.sheet_name}"')

        ws = wb[self.sheet_name]

        header_row_idx = None
        for i, row in enumerate(ws.iter_rows(min_row=1, max_row=200, values_only=True), start=1):
            row_vals = [_cell_str(v).lower() for v in row]
            if "descripción" in row_vals and "habilitado" in row_vals and "ocupación" in row_vals:
                header_row_idx = i
                break
        if header_row_idx is None:
            raise ValueError('No se encontró encabezado esperado en "Cálculo Ocupación"')

        # Tuplas (row, kind, bloque_encabezado): el nombre de bloque (columna C en la fila U-x...)
        # desambigua el mismo código repetido en secciones distintas (p. ej. U-2.4.8. intensivos vs intermedios).
        records: list[tuple[OcupacionRow, str, str]] = []

        current_code = ""
        current_name = ""

        for row in ws.iter_rows(min_row=header_row_idx + 1, values_only=True):
            # En el archivo observado: columnas relevantes suelen ser B..F (2..6)
            b = _cell_str(row[1] if len(row) > 1 else None)
            c = _cell_str(row[2] if len(row) > 2 else None)

            if b and FICHA_SUBSERVICIO_CODE_RE.match(b + (" " if not b.endswith(" ") else "")):
                # Fila que define subservicio
                current_code = b.strip()
                current_name = c.strip()

                habilitado = _as_number(row[2] if len(row) > 2 else None)
                en_operacion = _as_number(row[3] if len(row) > 3 else None)
                ocupacion = _as_number(row[4] if len(row) > 4 else None)
                porcentaje = _as_number(row[5] if len(row) > 5 else None)

                # Si la fila solo trae "código + nombre", la métrica vendrá después
                if any(v is not None for v in (habilitado, en_operacion, ocupacion, porcentaje)):
                    records.append(
                        (
                            OcupacionRow(
                                codigo_subservicio=current_code,
                                nombre_subservicio=current_name,
                                habilitado=habilitado,
                                en_operacion=en_operacion,
                                ocupacion=ocupacion,
                                porcentaje_ocupacion=porcentaje,
                            ),
                            "header",
                            current_name,
                        )
                    )
                continue

            # Fila con datos bajo el bloque actual (Descripción + valores)
            descripcion = b
            if current_code and descripcion and (not FICHA_SUBSERVICIO_CODE_RE.match(descripcion)):
                habilitado = _as_number(row[2] if len(row) > 2 else None)
                en_operacion = _as_number(row[3] if len(row) > 3 else None)
                ocupacion = _as_number(row[4] if len(row) > 4 else None)
                porcentaje = _as_number(row[5] if len(row) > 5 else None)
                if any(v is not None for v in (habilitado, en_operacion, ocupacion, porcentaje)):
                    records.append(
                        (
                            OcupacionRow(
                                codigo_subservicio=current_code,
                                nombre_subservicio=(current_name or descripcion).strip(),
                                habilitado=habilitado,
                                en_operacion=en_operacion,
                                ocupacion=ocupacion,
                                porcentaje_ocupacion=porcentaje,
                            ),
                            "detail",
                            current_name,
                        )
                    )

        # Agregar primero por (código, encabezado de bloque): el Excel puede repetir el mismo U-x
        # en dos secciones (mismo código, distinto nombre de bloque). Luego unimos por código único
        # para el DW: totales sumados y % = ocupación total / en operación total (o habilitado).
        def _n(v: float | None) -> float:
            return 0.0 if v is None else float(v)

        def _ratio_ocupacion_por_fila_excel(r: OcupacionRow) -> float | None:
            """
            Replica la columna «% ocupación» típica de la ficha: si hay camas en operación,
            el % es ocupación / en operación (p. ej. 4/4 = 100 % aunque habilitado sea 7);
            si no, ocupación / habilitado.
            """
            oi = _n(r.ocupacion)
            en = _n(r.en_operacion)
            ha = _n(r.habilitado)
            if en > 0:
                return oi / en
            if ha > 0:
                return oi / ha
            return None

        def _ratio_ocupacion_totales(ocup_tot: float, en_tot: float, hab_tot: float) -> float | None:
            if en_tot > 0:
                return ocup_tot / en_tot
            if hab_tot > 0:
                return ocup_tot / hab_tot
            return None

        def _aggregate_block(code: str, bloque: str, rows: list[tuple[OcupacionRow, str]]) -> dict[str, object] | None:
            kinds = {k for _, k in rows}
            use_header = "header" in kinds and "detail" not in kinds
            selected = [(r, k) for (r, k) in rows if (k == "header") == use_header]

            acc: dict[str, object] | None = None
            for r, _k in selected:
                if acc is None:
                    acc = {
                        "codigo_subservicio": code,
                        "bloque_encabezado": (bloque or "").strip(),
                        "nombre_subservicio": (r.nombre_subservicio or "").strip(),
                        "habilitado": _n(r.habilitado),
                        "en_operacion": _n(r.en_operacion),
                        "ocupacion": _n(r.ocupacion),
                        "porcentaje_ocupacion": None,
                    }
                    continue
                acc["habilitado"] = float(acc["habilitado"]) + _n(r.habilitado)  # type: ignore[assignment]
                acc["en_operacion"] = float(acc["en_operacion"]) + _n(r.en_operacion)  # type: ignore[assignment]
                acc["ocupacion"] = float(acc["ocupacion"]) + _n(r.ocupacion)  # type: ignore[assignment]
                if (r.nombre_subservicio or "").strip():
                    acc["nombre_subservicio"] = (r.nombre_subservicio or "").strip()

            if acc is None:
                return None

            n_sel = len(selected)
            if n_sel > 1:
                ratios: list[float] = []
                for r, _k in selected:
                    ratio = _ratio_ocupacion_por_fila_excel(r)
                    if ratio is not None:
                        ratios.append(ratio)
                acc["porcentaje_ocupacion"] = (sum(ratios) / len(ratios)) if ratios else None
            else:
                r0 = selected[0][0]
                acc["porcentaje_ocupacion"] = _ratio_ocupacion_por_fila_excel(r0)
            return acc

        by_code_bloque: dict[tuple[str, str], list[tuple[OcupacionRow, str]]] = {}
        for r, kind, bloque in records:
            code = (r.codigo_subservicio or "").strip()
            if not code:
                continue
            bloque_key = (bloque or "").strip() or "_"
            by_code_bloque.setdefault((code, bloque_key), []).append((r, kind))

        partials: list[dict[str, object]] = []
        for (code, bloque_key), rows in by_code_bloque.items():
            acc = _aggregate_block(code, bloque_key, rows)
            if acc is not None:
                partials.append(acc)

        by_code_final: dict[str, list[dict[str, object]]] = {}
        for acc in partials:
            c = str(acc["codigo_subservicio"])
            by_code_final.setdefault(c, []).append(acc)

        agg: dict[str, dict[str, object]] = {}
        for code, parts in by_code_final.items():
            if len(parts) == 1:
                agg[code] = parts[0]
                continue
            hab_tot = sum(float(p["habilitado"]) for p in parts)
            en_tot = sum(float(p["en_operacion"]) for p in parts)
            ocup_tot = sum(float(p["ocupacion"]) for p in parts)
            bloques = sorted({str(p.get("bloque_encabezado") or "").strip() for p in parts if str(p.get("bloque_encabezado") or "").strip()})
            nombre_merged = " · ".join(bloques) if bloques else str(parts[0].get("nombre_subservicio") or code)
            agg[code] = {
                "codigo_subservicio": code,
                "bloque_encabezado": " · ".join(bloques),
                "nombre_subservicio": nombre_merged,
                "habilitado": hab_tot,
                "en_operacion": en_tot,
                "ocupacion": ocup_tot,
                "porcentaje_ocupacion": _ratio_ocupacion_totales(ocup_tot, en_tot, hab_tot),
            }

        out: list[OcupacionRow] = []
        for v in agg.values():
            hab = float(v["habilitado"])
            ocup = float(v["ocupacion"])
            enop = float(v["en_operacion"])
            pct = v.get("porcentaje_ocupacion")
            out.append(
                OcupacionRow(
                    codigo_subservicio=str(v["codigo_subservicio"]),
                    nombre_subservicio=str(v["nombre_subservicio"] or v["codigo_subservicio"]),
                    habilitado=hab,
                    en_operacion=enop,
                    ocupacion=ocup,
                    porcentaje_ocupacion=float(pct) if pct is not None else None,
                )
            )
        return out


@dataclass(frozen=True)
class GraficoSerieRow:
    sheet_name: str
    chart_title: str
    chart_index: int
    chart_kind: str
    chart_grouping: str
    serie_name: str
    categoria: str
    valor: float | None


def _iter_chart_title(chart: Any) -> str:
    t = getattr(chart, "title", None)
    if t is None:
        return ""
    # Intento robusto para openpyxl: chart.title puede contener RichText
    try:
        tx = t.tx
        rich = tx.rich
        parts = []
        for p in rich.p:
            for r in p.r:
                parts.append(getattr(r.t, "value", None) or getattr(r, "t", "") or "")
        return "".join(parts).strip()
    except Exception:
        pass
    try:
        return str(t).strip()
    except Exception:
        return ""


def _read_range_values(ws, ref: str) -> list[Any]:
    # ref típico: "'GRAFICAS '!$D$4:$D$10" o "GRAFICAS!$A$1:$A$3"
    ref = ref.strip()
    if "!" in ref:
        _, addr = ref.split("!", 1)
    else:
        addr = ref
    addr = addr.replace("$", "").strip().strip("'")
    cells = ws[addr]
    if isinstance(cells, tuple):
        # puede ser matriz 2D
        out = []
        for row in cells:
            if isinstance(row, tuple):
                out.extend([c.value for c in row])
            else:
                out.append(row.value)
        return out
    return [cells.value]


class ExtractorGraficas:
    """
    - Lee ws._charts
    - Extrae títulos
    - Mapea series a datos tabulares (categoría, valor)
    """

    sheet_name = "GRAFICAS "

    def extract(self, xlsx_path: str) -> list[GraficoSerieRow]:
        wb = load_workbook(xlsx_path, read_only=False, data_only=True)
        if self.sheet_name not in wb.sheetnames:
            raise ValueError(f'No existe la hoja requerida "{self.sheet_name}"')

        ws = wb[self.sheet_name]
        charts: Iterable[Any] = getattr(ws, "_charts", []) or []

        rows: list[GraficoSerieRow] = []
        for chart_index, chart in enumerate(charts, start=1):
            title = _iter_chart_title(chart) or "SIN_TITULO"
            chart_kind = getattr(chart, "__class__", type("X", (), {})).__name__ or ""
            chart_grouping = _cell_str(getattr(chart, "grouping", "") or "")
            for s in getattr(chart, "series", []) or []:
                serie_name = ""
                try:
                    # openpyxl suele exponer s.title como SeriesLabel con atributo .v
                    t = getattr(s, "title", None)
                    if t is None:
                        serie_name = ""
                    elif getattr(t, "v", None):
                        serie_name = _cell_str(t.v)
                    else:
                        serie_name = _cell_str(str(t))
                except Exception:
                    serie_name = ""

                cats = []
                vals = []

                try:
                    if getattr(s, "cat", None) is not None and getattr(s.cat, "strRef", None) is not None:
                        cats = _read_range_values(ws, s.cat.strRef.f)
                    elif getattr(s, "cat", None) is not None and getattr(s.cat, "numRef", None) is not None:
                        cats = _read_range_values(ws, s.cat.numRef.f)
                except Exception:
                    cats = []

                try:
                    if getattr(s, "val", None) is not None and getattr(s.val, "numRef", None) is not None:
                        vals = _read_range_values(ws, s.val.numRef.f)
                except Exception:
                    vals = []

                # Emparejar por longitud
                n = max(len(cats), len(vals))
                for i in range(n):
                    categoria = _cell_str(cats[i] if i < len(cats) else i + 1)
                    valor = _as_number(vals[i] if i < len(vals) else None)
                    rows.append(
                        GraficoSerieRow(
                            sheet_name=self.sheet_name,
                            chart_title=title,
                            chart_index=chart_index,
                            chart_kind=chart_kind,
                            chart_grouping=chart_grouping,
                            serie_name=serie_name,
                            categoria=categoria,
                            valor=valor,
                        )
                    )

        return rows

