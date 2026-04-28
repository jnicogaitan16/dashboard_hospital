"""Extractor de la hoja 'Cálculo': áreas en m² y sub-servicios con unidad de medida."""

from __future__ import annotations

import re
from dataclasses import dataclass

from openpyxl.workbook.workbook import Workbook
from unidecode import unidecode


@dataclass(frozen=True)
class AreaServicio:
    codigo: str
    nombre: str
    m2_intervenidos: float
    pct_habilitado: float | None
    pct_ocupacion: float | None
    m2_ponderados_check: float | None


@dataclass(frozen=True)
class SubservicioDetalle:
    codigo_servicio_padre: str
    nombre: str
    unidad_medida: str
    cantidad_habilitada: int | None
    cantidad_ocupada: int | None
    pct_ocupacion: float | None


REGEX_CODIGO = re.compile(r"^(U-|U\+C\s*-?\s*|C-)\d", re.IGNORECASE)

UNIDAD_MAP = {
    "CAMA": "CAMA",
    "SALA": "SALA",
    "CONSULTORIO": "CONSULTORIO",
    "LABORATORIO": "LABORATORIO",
    "PUESTO": "PUESTO",
    "PUESTOS": "PUESTO",
    "ANEXO": "ANEXO",
    "CENTRAL": "CENTRAL",
    "NEVERA": "NEVERA",
}


def normalizar_unidad(valor) -> str:
    if not valor:
        return "UN"
    v = unidecode(str(valor).strip().upper())
    # Singularizar (salvo casos especiales)
    if v.endswith("S") and v not in ("PUESTOS",):
        v = v.rstrip("S")
    return UNIDAD_MAP.get(v, "UN")


class ExtractorCalculoAreas:
    sheet_name = "Cálculo"

    def __init__(self, workbook: Workbook):
        self.ws = workbook[self.sheet_name]

    def extraer_areas(self) -> list[AreaServicio]:
        out: list[AreaServicio] = []
        # Algunos archivos traen dimensiones vacías y `max_row` puede ser None en modo read_only.
        # Iteramos por filas reales para evitar depender de `max_row`.
        for r, row in enumerate(self.ws.iter_rows(min_row=2, values_only=True), start=2):
            cod = row[0] if len(row) > 0 else None
            if not (isinstance(cod, str) and REGEX_CODIGO.match(cod.strip())):
                continue

            nombre = row[1] if len(row) > 1 else None
            pct_h = row[2] if len(row) > 2 else None
            pct_o = row[3] if len(row) > 3 else None
            m2 = row[6] if len(row) > 6 else None  # Col G (índice 7)
            m2_pond = row[7] if len(row) > 7 else None  # Col H

            if not isinstance(m2, (int, float)) or m2 <= 0:
                continue

            out.append(
                AreaServicio(
                    codigo=cod.strip(),
                    nombre=str(nombre).strip() if nombre else "",
                    m2_intervenidos=float(m2),
                    pct_habilitado=float(pct_h) if isinstance(pct_h, (int, float)) else None,
                    pct_ocupacion=float(pct_o) if isinstance(pct_o, (int, float)) else None,
                    m2_ponderados_check=float(m2_pond) if isinstance(m2_pond, (int, float)) else None,
                )
            )
        return out

    def extraer_subservicios(self) -> list[SubservicioDetalle]:
        out: list[SubservicioDetalle] = []
        codigo_padre_actual: str | None = None

        for r, row in enumerate(self.ws.iter_rows(min_row=2, values_only=True), start=2):
            cod = row[0] if len(row) > 0 else None
            if isinstance(cod, str) and REGEX_CODIGO.match(cod.strip()):
                codigo_padre_actual = cod.strip()

            nombre = row[12] if len(row) > 12 else None  # Col M
            unidad_raw = row[13] if len(row) > 13 else None  # Col N
            cant_h = row[14] if len(row) > 14 else None  # Col O
            cant_o = row[15] if len(row) > 15 else None  # Col P
            pct = row[16] if len(row) > 16 else None  # Col Q

            if not nombre or not unidad_raw:
                continue

            out.append(
                SubservicioDetalle(
                    codigo_servicio_padre=codigo_padre_actual or "",
                    nombre=str(nombre).strip(),
                    unidad_medida=normalizar_unidad(unidad_raw),
                    cantidad_habilitada=int(cant_h) if isinstance(cant_h, (int, float)) else None,
                    cantidad_ocupada=int(cant_o) if isinstance(cant_o, (int, float)) else None,
                    pct_ocupacion=float(pct) if isinstance(pct, (int, float)) else None,
                )
            )
        return out

