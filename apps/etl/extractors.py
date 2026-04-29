from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable, Sequence

from openpyxl import load_workbook


# Cabeceras de bloque en columna B: U-x… (hospitalización/urgencias) y C-x… (consulta externa / ambulatorio).
FICHA_SUBSERVICIO_CODE_RE = re.compile(
    r"^U(?:\+C)?\s*-?\d+(?:\.\d+)+\.\s*$"
    r"|^U-\d+(?:\.\d+)+\.\s*$"
    r"|^C-\d+(?:\.\d+)+\.\s*$"
)

# Encabezados numéricos tipo "4.1", "4.2", etc. (bloques no pertenecientes a camas).
# En algunos formatos de ficha, después de la tabla de camas aparecen secciones
# numeradas (p.ej. parqueaderos, áreas exteriores) con columnas similares.
FICHA_SECCION_NUMERICA_RE = re.compile(r"^\d+(?:\.\d+)+\s*$")

# Filas que no representan camas (pueden aparecer con estructura tabular similar).
# Se filtran por texto en "Descripción"/nombre.
FICHA_NO_CAMAS_TOKENS = (
    "PARQUEADER",
    "PARQUEO",
    "ÁREAS EXTERIORES",
    "AREAS EXTERIORES",
    "AREA EXTERIOR",
    "AREAS EXTERIOR",
    "ZONA EXTERIOR",
    "EXTERIORES",
)

FICHA_UC_NO_CAMAS_CODE_RE = re.compile(r"^U\+C\s*-?\s*4(?:\.\d+)*\.\s*$", re.IGNORECASE)

# Para el KPI oficial de camas censables del hospital:
# - Hospitalización adultos (MI y cirugía): SOLO Unipersonales/Comunes/Aislados.
#   Se excluyen recursos funcionales tipo sala/procedimientos/recuperación.
FICHA_CAMAS_CENSABLES_DETALLE_RE = re.compile(
    r"\b(UNIPERSONAL(?:ES)?|COMUN(?:ES)?|AISLAD(?:O|OS|A|AS))\b",
    re.IGNORECASE,
)
FICHA_CODIGOS_HOSPITALIZACION_ADULTOS = ("U-2.4.2.", "U-2.4.4.")


def _norm_u(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return ""
    # Colapsar espacios para tolerar variantes como "Cuidados  intermedios".
    s = " ".join(s.split())
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.upper()


def _es_fila_no_camas(codigo: str, nombre: str) -> bool:
    """
    Determina si una fila pertenece a secciones no relacionadas con camas.

    Regla principal:
    - Excluir bloque U+C 4.* (en los archivos observados corresponde a infraestructura/exteriores/parqueaderos).
    - Excluir por tokens de texto (parqueaderos, exteriores, etc.).
    """
    cod = (codigo or "").strip()
    nom_u = (nombre or "").strip().upper()
    if cod and FICHA_UC_NO_CAMAS_CODE_RE.match(cod):
        return True
    return any(tok in nom_u for tok in FICHA_NO_CAMAS_TOKENS)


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

        # Override opcional (alineación con hoja `Cálculo`):
        # En algunos archivos, el consolidado de UCI/Intermedios en la hoja `Cálculo`
        # (O=habilitado, P=ocupadas) puede diferir de lo que aparece en `Cálculo Ocupación`.
        # Como el usuario valida ocupación con fórmulas tipo SUMA(P54;P56), priorizamos
        # esos valores para U-2.4.8 cuando estén disponibles.
        uci_override: dict[str, tuple[float | None, float | None]] = {}
        if "Cálculo" in wb.sheetnames:
            try:
                ws_calc = wb["Cálculo"]

                def _find_op_for(label: str) -> tuple[float | None, float | None] | None:
                    want = _norm_u(label)
                    max_r = min(int(getattr(ws_calc, "max_row", 0) or 200), 400)
                    for r in range(1, max_r + 1):
                        # En archivos reales, el rótulo puede estar en B o en M (según plantilla/merge).
                        v_b = ws_calc.cell(row=r, column=2).value   # B
                        v_m = ws_calc.cell(row=r, column=13).value  # M
                        if _norm_u(_cell_str(v_b)) == want or _norm_u(_cell_str(v_m)) == want:
                            # fila siguiente suele tener 'CAMA' + números en O/P
                            hab = _as_number(ws_calc.cell(row=r + 1, column=15).value)  # O
                            occ = _as_number(ws_calc.cell(row=r + 1, column=16).value)  # P
                            return hab, occ
                    return None

                intens = _find_op_for("Cuidados intensivos adultos")
                inter = _find_op_for("Cuidados intermedios adultos")
                if intens:
                    uci_override["intensivos"] = intens
                if inter:
                    uci_override["intermedios"] = inter
            except Exception:
                uci_override = {}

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

            # Si aparece una sección numerada (p.ej. "4.1", "4.2"), reseteamos el contexto:
            # evita que filas posteriores se cuelguen del último subservicio U/C visto.
            if b and FICHA_SECCION_NUMERICA_RE.match(b):
                current_code = ""
                current_name = ""
                continue

            if b and FICHA_SUBSERVICIO_CODE_RE.match(b + (" " if not b.endswith(" ") else "")):
                # Fila que define subservicio
                # Guardrail: hay códigos U+C (bloque 4.*) que no representan camas.
                # Si se detectan, se ignoran y se resetea el contexto.
                if _es_fila_no_camas(b, c):
                    current_code = ""
                    current_name = ""
                    continue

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
                # Guardrail: excluir filas que no representan camas (p.ej. parqueaderos).
                # Estas filas pueden venir con valores en columnas equivalentes, pero no deben
                # entrar al cálculo de ocupación/camas.
                if _es_fila_no_camas(current_code, descripcion) or _es_fila_no_camas(current_code, current_name):
                    continue

                # Regla de camas censables: si estamos dentro de Hospitalización adultos (MI/cirugía),
                # solo aceptar líneas de detalle que correspondan a tipos de cama (unipersonales, comunes, aislados).
                # Esto evita que se cuelen filas como "procedimientos", "recuperación", etc.
                if current_code in FICHA_CODIGOS_HOSPITALIZACION_ADULTOS:
                    desc_u = _norm_u(descripcion)
                    if not FICHA_CAMAS_CENSABLES_DETALLE_RE.search(desc_u):
                        continue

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

        # Override de UCI/Intermedios desde hoja `Cálculo` (O/P) si está disponible.
        # Esto alinea el numerador con fórmulas del usuario (ej. SUMA(P54;P56)).
        if uci_override and "U-2.4.8." in agg:
            hab_i, occ_i = uci_override.get("intensivos", (None, None))
            hab_m, occ_m = uci_override.get("intermedios", (None, None))
            if hab_i is not None and hab_m is not None and occ_i is not None and occ_m is not None:
                hab_tot = float(hab_i) + float(hab_m)
                occ_tot = float(occ_i) + float(occ_m)
                agg["U-2.4.8."]["habilitado"] = hab_tot
                agg["U-2.4.8."]["ocupacion"] = occ_tot
                # El % se recalcula con el mismo criterio (ocupación / habilitado) para consistencia.
                agg["U-2.4.8."]["porcentaje_ocupacion"] = (occ_tot / hab_tot) if hab_tot > 0 else None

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


def _norm_cat_chart(s: str) -> str:
    s = _cell_str(s).lower()
    s = unicodedata.normalize("NFC", s)
    s = " ".join(s.split())
    return s


def _serie_es_pct_graficas(serie_name: str) -> bool:
    u = _cell_str(serie_name).upper()
    return "%" in u or "PORCENTAJE" in u


def _serie_es_disp_graficas(serie_name: str) -> bool:
    u = _cell_str(serie_name).upper()
    if _serie_es_pct_graficas(serie_name):
        return False
    if "OCUP" in u:
        return False
    return "DISPONIBLE" in u or "INFRA" in u


def _serie_es_ocup_graficas(serie_name: str) -> bool:
    u = _cell_str(serie_name).upper()
    if _serie_es_pct_graficas(serie_name):
        return False
    return "OCUP" in u


def _titulo_chart_es_servicio_urgencias(chart_title: str) -> bool:
    t = _cell_str(chart_title).upper()
    return "SERVICIO" in t and "URGENCIAS" in t


def _resolve_graficas_sheet_name(wb: Any) -> str:
    """Acepta ``GRAFICAS ``, ``GRAFICAS``, ``  GRAFICAS  `` y variantes."""
    if "GRAFICAS " in wb.sheetnames:
        return "GRAFICAS "
    for n in wb.sheetnames:
        if "".join(_cell_str(n).upper().split()) == "GRAFICAS":
            return n
    raise ValueError('No existe una hoja llamada "GRAFICAS" (con o sin espacio final).')


def _servicio_urgencias_tabla_map(ws: Any) -> dict[str, tuple[float | None, float | None]] | None:
    """
    Localiza el bloque tabular SERVICIO URGENCIAS en la hoja GRAFICAS y devuelve
    descripción normalizada -> (disponibles, ocupados).

    Cuando Excel enlaza mal la serie «ocupación» al mismo rango que «disponible»,
    el gráfico y openpyxl repiten valores; contra la tabla fuente recuperamos ocupación correcta.

    Importante: no usar solo ``ws.max_column`` para acotar el barrido: en archivos reales
    la tabla puede estar en columnas U–W y ``max_column`` quedar demasiado pequeño.
    """
    max_r = min(int(getattr(ws, "max_row", None) or 200), 250)
    # Barrer siempre hasta ~columna CZ: tablas de gráficos suelen estar a la derecha.
    dim_c = int(getattr(ws, "max_column", None) or 0)
    max_c = max(104, min(dim_c + 20, 120))

    header_row_idx: int | None = None
    col_descr = col_disp = col_ocup = None

    def _fila_tiene_encabezados_urgencias(r: int) -> tuple[int | None, int | None, int | None]:
        disp_c = ocup_c = descr_c = None
        for c in range(1, max_c + 1):
            v = _cell_str(ws.cell(row=r, column=c).value)
            if not v:
                continue
            u = v.upper()
            if "DESCRIPC" in u:
                descr_c = c
            elif "DISPONIBLE" in u and ("INFRA" in u or "INFRAESTRUCTURA" in u):
                disp_c = c
            elif "OCUP" in u and ("SUBRED" in u or "SUROC" in u or "SUROCC" in u):
                ocup_c = c
        if disp_c is None or ocup_c is None:
            return None, None, None
        if descr_c is None:
            left = min(int(disp_c), int(ocup_c))
            if left > 1:
                descr_c = left - 1
        return descr_c, disp_c, ocup_c

    for r in range(1, max_r + 1):
        descr_c, disp_c, ocup_c = _fila_tiene_encabezados_urgencias(r)
        if descr_c is not None and disp_c is not None and ocup_c is not None:
            header_row_idx = r
            col_descr = descr_c
            col_disp = disp_c
            col_ocup = ocup_c
            break

    if header_row_idx is None:
        return None

    out: dict[str, tuple[float | None, float | None]] = {}
    blanks = 0
    for r in range(header_row_idx + 1, header_row_idx + 60):
        desc = _cell_str(ws.cell(row=r, column=int(col_descr)).value)
        if len(desc) < 2:
            blanks += 1
            if blanks >= 4:
                break
            continue
        blanks = 0
        d = _as_number(ws.cell(row=r, column=int(col_disp)).value)
        o = _as_number(ws.cell(row=r, column=int(col_ocup)).value)
        out[_norm_cat_chart(desc)] = (d, o)

    return out if out else None


def _rank_candidato_disp_ocup_fila(
    t: tuple[float | None, float | None, int, int],
) -> tuple[int | float, ...]:
    """
    Desempata varias celdas con la misma etiqueta (p. ej. duplicado gráfico vs tabla).

    Prioridad: ocup < disponible (ocupación parcial) sobre ocup == disponible
    (suele ser el error del chart duplicando la columna infraestructura). A igual
    criterio, gana la fila más baja en la hoja (la tabla real suele estar debajo).
    """
    d, o, r, _c = t
    rr = int(r)
    if d is None and o is None:
        return (99, rr)
    if d is None or (isinstance(d, (int, float)) and float(d) <= 0):
        return (98, rr)
    if o is None:
        return (2, -rr, 0.0)
    fd, fo = float(d), float(o)
    if fo < fd - 1e-9:
        # Entre filas con la misma etiqueta y ocupación parcial, prioriza la más baja
        # en la hoja; a igual fila, menor |disp - ocup| (más “ajustado” al cupo).
        return (0, -rr, abs(fd - fo))
    if abs(fo - fd) <= 1e-9:
        return (1, -rr)
    if fo > fd + 1e-9:
        return (50, rr, fo - fd)
    return (99, rr)


def _mejor_par_disp_ocup(
    candidatos: list[tuple[float | None, float | None, int, int]],
) -> tuple[float | None, float | None]:
    if not candidatos:
        return None, None
    best = min(candidatos, key=_rank_candidato_disp_ocup_fila)
    return best[0], best[1]


def _servicio_urgencias_tabla_por_coincidencia_etiquetas(
    ws: Any,
    categorias_grafico: Sequence[str],
) -> dict[str, tuple[float | None, float | None]]:
    """
    Para cada texto de categoría del gráfico, busca en la hoja una celda cuyo
    contenido coincida y toma como (disponible, ocupación) los **dos valores
    numéricos a la derecha** (típicamente columnas infraestructura / subred).

    Evita depender únicamente de la fila de encabezados: en libros grandes la
    primera tabla que coincide por columnas puede no ser Servicio Urgencias.

    Si la misma etiqueta aparece más de una vez (p. ej. rango del gráfico duplicado
    con ocupación = disponible), se elige la fila coherente con ocupación parcial
    cuando exista.
    """
    wanted_full = {_norm_cat_chart(_cell_str(x)) for x in categorias_grafico if _cell_str(x)}
    if not wanted_full:
        return {}

    max_r = min(int(getattr(ws, "max_row", None) or 280), 320)
    max_c_scan = max(104, min(int(getattr(ws, "max_column", None) or 40) + 40, 120))

    cands: dict[str, list[tuple[float | None, float | None, int, int]]] = defaultdict(list)

    for r in range(1, max_r + 1):
        for c in range(1, max_c_scan - 2):
            raw = ws.cell(row=r, column=c).value
            v = _cell_str(raw)
            if len(v) < 3:
                continue
            vn = _norm_cat_chart(v)
            if vn not in wanted_full:
                continue

            d = _as_number(ws.cell(row=r, column=c + 1).value)
            oc = _as_number(ws.cell(row=r, column=c + 2).value)
            if d is None and oc is None:
                continue
            cands[vn].append((d, oc, r, c))

    out: dict[str, tuple[float | None, float | None]] = {}
    for vn, lst in cands.items():
        d, o = _mejor_par_disp_ocup(lst)
        out[vn] = (d, o)

    return out


def _servicio_urgencias_tabla_resolver(
    ws: Any,
    categorias_grafico: Sequence[str],
) -> dict[str, tuple[float | None, float | None]] | None:
    """
    Combina detección por fila de encabezados y búsqueda por etiqueta de fila.
    Prioridad: valores hallados por coincidencia exacta/fila (sobrescriben el mapa por cabecera).
    """
    por_hdr = _servicio_urgencias_tabla_map(ws) or {}
    por_lbl = _servicio_urgencias_tabla_por_coincidencia_etiquetas(ws, categorias_grafico)
    merged = {**por_hdr, **por_lbl}
    return merged if merged else None


def _grafico_rows_override_desde_tabla_urgencias(
    ws: Any,
    chart_title: str,
    chart_index: int,
    chart_kind: str,
    chart_grouping: str,
    sheet_name: str,
    rows_flat: list[GraficoSerieRow],
) -> list[GraficoSerieRow]:
    """Reemplaza valores de un único chart si existe tabla SERVICIO URGENCIAS en la hoja."""
    if not _titulo_chart_es_servicio_urgencias(chart_title):
        return rows_flat

    cats_graf = list(dict.fromkeys(r.categoria for r in rows_flat if _cell_str(r.categoria)))
    tabla = _servicio_urgencias_tabla_resolver(ws, cats_graf)
    if not tabla:
        return rows_flat

    def nuevo_valor(serie_name: str, cat: str) -> float | None:
        cat_n = _norm_cat_chart(cat)
        cand = tabla.get(cat_n)
        if cand is None:
            for k_tab, tup in tabla.items():
                if k_tab and (k_tab in cat_n or cat_n in k_tab):
                    cand = tup
                    break
        if cand is None:
            return None
        disp, ocup = cand
        if _serie_es_pct_graficas(serie_name):
            if disp is None or ocup is None or disp <= 0:
                return None
            return float((Decimal(str(ocup)) / Decimal(str(disp))) * Decimal("100"))
        if _serie_es_disp_graficas(serie_name):
            return float(disp) if disp is not None else None
        if _serie_es_ocup_graficas(serie_name):
            return float(ocup) if ocup is not None else None
        return None

    nuevo: list[GraficoSerieRow] = []
    for row in rows_flat:
        nv = nuevo_valor(row.serie_name, row.categoria)
        if nv is None:
            nuevo.append(row)
        else:
            nuevo.append(
                GraficoSerieRow(
                    sheet_name=sheet_name,
                    chart_title=row.chart_title,
                    chart_index=row.chart_index,
                    chart_kind=chart_kind,
                    chart_grouping=chart_grouping,
                    serie_name=row.serie_name,
                    categoria=row.categoria,
                    valor=nv,
                )
            )
    return nuevo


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
        sheet_resuelto = _resolve_graficas_sheet_name(wb)
        ws = wb[sheet_resuelto]
        charts: Iterable[Any] = getattr(ws, "_charts", []) or []

        rows: list[GraficoSerieRow] = []
        for chart_index, chart in enumerate(charts, start=1):
            title = _iter_chart_title(chart) or "SIN_TITULO"
            chart_kind = getattr(chart, "__class__", type("X", (), {})).__name__ or ""
            chart_grouping = _cell_str(getattr(chart, "grouping", "") or "")
            chunk: list[GraficoSerieRow] = []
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
                    chunk.append(
                        GraficoSerieRow(
                            sheet_name=sheet_resuelto,
                            chart_title=title,
                            chart_index=chart_index,
                            chart_kind=chart_kind,
                            chart_grouping=chart_grouping,
                            serie_name=serie_name,
                            categoria=categoria,
                            valor=valor,
                        )
                    )
            chunk = _grafico_rows_override_desde_tabla_urgencias(
                ws, title, chart_index, chart_kind, chart_grouping, sheet_resuelto, chunk
            )
            rows.extend(chunk)

        return rows

