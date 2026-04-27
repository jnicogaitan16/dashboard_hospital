from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from openpyxl import load_workbook


U_CODE_RE = re.compile(r"^U(?:\+C)?\s*-?\d+(?:\.\d+)+\.\s*$|^U-\d+(?:\.\d+)+\.\s*$")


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
    - Detecta bloques por regex U-x.x.x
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

        records: list[OcupacionRow] = []

        current_code = ""
        current_name = ""

        for row in ws.iter_rows(min_row=header_row_idx + 1, values_only=True):
            # En el archivo observado: columnas relevantes suelen ser B..F (2..6)
            b = _cell_str(row[1] if len(row) > 1 else None)
            c = _cell_str(row[2] if len(row) > 2 else None)

            if b and U_CODE_RE.match(b + (" " if not b.endswith(" ") else "")):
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
                        OcupacionRow(
                            codigo_subservicio=current_code,
                            nombre_subservicio=current_name,
                            habilitado=habilitado,
                            en_operacion=en_operacion,
                            ocupacion=ocupacion,
                            porcentaje_ocupacion=porcentaje,
                        )
                    )
                continue

            # Fila con datos bajo el bloque actual (Descripción + valores)
            descripcion = b
            if current_code and descripcion and (not U_CODE_RE.match(descripcion)):
                habilitado = _as_number(row[2] if len(row) > 2 else None)
                en_operacion = _as_number(row[3] if len(row) > 3 else None)
                ocupacion = _as_number(row[4] if len(row) > 4 else None)
                porcentaje = _as_number(row[5] if len(row) > 5 else None)
                if any(v is not None for v in (habilitado, en_operacion, ocupacion, porcentaje)):
                    records.append(
                        OcupacionRow(
                            codigo_subservicio=current_code,
                            nombre_subservicio=(current_name or descripcion).strip(),
                            habilitado=habilitado,
                            en_operacion=en_operacion,
                            ocupacion=ocupacion,
                            porcentaje_ocupacion=porcentaje,
                        )
                    )

        # Deduplicar por código tomando el último registro observado (más cercano al final)
        by_code: dict[str, OcupacionRow] = {}
        for r in records:
            if r.codigo_subservicio:
                by_code[r.codigo_subservicio] = r
        return list(by_code.values())


@dataclass(frozen=True)
class GraficoSerieRow:
    sheet_name: str
    chart_title: str
    chart_index: int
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
                            serie_name=serie_name,
                            categoria=categoria,
                            valor=valor,
                        )
                    )

        return rows

