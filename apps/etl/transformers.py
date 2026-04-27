from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from apps.etl.extractors import GraficoSerieRow, OcupacionRow


SPACE_RE = re.compile(r"\s+")


def normalize_text(s: str) -> str:
    s = (s or "").strip()
    s = SPACE_RE.sub(" ", s)
    return s


def to_percentage(value: float | None) -> Decimal | None:
    if value is None:
        return None
    # Si viene en escala 0..1, convertimos a 0..100
    if 0 <= value <= 1:
        value = value * 100
    return Decimal(str(value))


def validate_range(name: str, value: Decimal | None, min_v: Decimal, max_v: Decimal) -> None:
    if value is None:
        return
    if value < min_v or value > max_v:
        raise ValueError(f"Valor fuera de rango para {name}: {value} (esperado {min_v}..{max_v})")


@dataclass(frozen=True)
class OcupacionTransformed:
    codigo_servicio: str
    nombre_servicio: str
    codigo_subservicio: str
    nombre_subservicio: str
    camas_disponibles: int
    camas_ocupadas: int
    ocupacion_pct: Decimal


def _split_servicio_subservicio(code: str) -> tuple[str, str]:
    """
    Divide un código de ficha en servicio (primer tramo) y subservicio (código completo).
    Ej.: U-2.4.8. → U-2 / U-2.4.8.; C-2.1.1. → C-2 / C-2.1.1.
    """
    code = normalize_text(code)
    # Primer segmento numérico tras el prefijo (U-2, U+C-2 si aplica, C-2).
    m = re.match(r"^(U(?:\+C)?\s*-?\d+|C-\d+)", code)
    if not m:
        return "", code
    return normalize_text(m.group(1)), code


def transform_ocupacion(rows: list[OcupacionRow]) -> list[OcupacionTransformed]:
    out: list[OcupacionTransformed] = []
    for r in rows:
        codigo_serv, codigo_sub = _split_servicio_subservicio(r.codigo_subservicio)
        nombre_sub = normalize_text(r.nombre_subservicio)
        nombre_serv = codigo_serv  # no hay nombre explícito en el contrato; usamos código como nombre por ahora

        habilitado = int(r.habilitado) if r.habilitado is not None else 0
        ocupadas = int(r.ocupacion) if r.ocupacion is not None else 0
        pct = to_percentage(r.porcentaje_ocupacion)

        if pct is None:
            pct = Decimal("0") if habilitado <= 0 else (Decimal(ocupadas) / Decimal(habilitado)) * Decimal("100")

        validate_range("ocupacion_pct", pct, Decimal("0"), Decimal("100"))

        if habilitado < 0 or ocupadas < 0:
            raise ValueError("Los valores de camas no pueden ser negativos")
        if ocupadas > habilitado and habilitado > 0:
            raise ValueError("camas_ocupadas no puede exceder camas_disponibles")

        out.append(
            OcupacionTransformed(
                codigo_servicio=codigo_serv,
                nombre_servicio=nombre_serv,
                codigo_subservicio=codigo_sub,
                nombre_subservicio=nombre_sub,
                camas_disponibles=habilitado,
                camas_ocupadas=ocupadas,
                ocupacion_pct=pct.quantize(Decimal("0.001")),
            )
        )
    return out


@dataclass(frozen=True)
class GraficoTransformed:
    chart_title: str
    chart_index: int
    chart_kind: str
    chart_grouping: str
    serie_name: str
    categoria: str
    valor: Decimal | None


def transform_graficas(rows: list[GraficoSerieRow]) -> list[GraficoTransformed]:
    out: list[GraficoTransformed] = []
    for r in rows:
        title = normalize_text(r.chart_title)
        serie = normalize_text(r.serie_name)
        cat = normalize_text(r.categoria)
        kind = normalize_text(r.chart_kind)
        grouping = normalize_text(r.chart_grouping)
        val = None if r.valor is None else Decimal(str(r.valor))
        out.append(
            GraficoTransformed(
                chart_title=title,
                chart_index=r.chart_index,
                chart_kind=kind,
                chart_grouping=grouping,
                serie_name=serie,
                categoria=cat,
                valor=val,
            )
        )
    return out

