"""Extractor de la sección 2.3 de la hoja 'Ficha': avisos detallados por servicio."""

from __future__ import annotations

from dataclasses import dataclass

from openpyxl.workbook.workbook import Workbook
from unidecode import unidecode


@dataclass(frozen=True)
class AvisoDetallado:
    codigo_servicio_aviso: str
    num_registrados: int | None
    num_atendidos: int | None
    num_pendientes: int | None
    fila_encabezado: int


BLOQUES_AVISOS: list[tuple[int, str]] = [
    (205, "servicios_generales"),
    (212, "mantenimiento_obras"),
    (219, "equipamiento_hospitalario"),
    (226, "cco"),
    (233, "limpieza_desinfeccion"),
    (240, "seguridad_vigilancia"),
    (247, "mantenimiento_tic"),
]

# Substrings robustos: el Excel puede variar singular/plural ("Registrado(s)", etc.).
ETIQUETA_REG = "registrad"
ETIQUETA_ATEN = "atendid"
ETIQUETA_PEND = "pendient"


class ExtractorAvisosFicha:
    sheet_name = "Ficha"

    def __init__(self, workbook: Workbook):
        self.ws = workbook[self.sheet_name]

    def _buscar_fila_etiqueta(self, fila_inicio: int, etiqueta: str, max_offset: int = 3) -> int | None:
        """
        Busca etiqueta en col K (índice 11) dentro de [fila_inicio-max_offset, fila_inicio+max_offset].
        """
        target = unidecode(etiqueta).lower()
        start = max(1, fila_inicio - max_offset)
        end = fila_inicio + max_offset
        for r in range(start, end + 1):
            v = self.ws.cell(r, 11).value
            if v and target in unidecode(str(v)).lower():
                return r
        return None

    @staticmethod
    def _to_int(v) -> int | None:
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return int(v)
        return None

    def extraer(self) -> list[AvisoDetallado]:
        out: list[AvisoDetallado] = []
        for fila_enc, codigo in BLOQUES_AVISOS:
            # Filas esperadas según contrato: enc+1 (registrados), enc+3 (atendidos), enc+5 (pendientes).
            r_reg = self._buscar_fila_etiqueta(fila_enc + 1, ETIQUETA_REG)
            r_aten = self._buscar_fila_etiqueta(fila_enc + 3, ETIQUETA_ATEN)
            r_pend = self._buscar_fila_etiqueta(fila_enc + 5, ETIQUETA_PEND)

            reg = self.ws.cell(r_reg, 23).value if r_reg else None
            aten = self.ws.cell(r_aten, 23).value if r_aten else None
            pend = self.ws.cell(r_pend, 23).value if r_pend else None

            out.append(
                AvisoDetallado(
                    codigo_servicio_aviso=codigo,
                    num_registrados=self._to_int(reg),
                    num_atendidos=self._to_int(aten),
                    num_pendientes=self._to_int(pend),
                    fila_encabezado=fila_enc,
                )
            )
        return out

