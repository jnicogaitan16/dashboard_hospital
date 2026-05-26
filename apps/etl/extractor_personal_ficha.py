"""Extractor de la sección 3.2 de la hoja 'Ficha': personal por empresa."""

from __future__ import annotations

from dataclasses import dataclass

from openpyxl.workbook.workbook import Workbook


@dataclass(frozen=True)
class RegistroPersonal:
    empresa_canonica: str
    rol_servicio: str
    cantidad: int


EMPRESA_VIRTUAL = "Subcontratistas Operativos"

EMPRESA_NORMALIZACION = {
    "promotora hospital de bosa": "Promotora Hospital de Bosa",
    "estatal de seguridad": "Estatal de Seguridad",
    "norde": "Norde",
    "rolopom": "Rolopom",
    "electro tec": "Electro TEC",
    "consorcio hospital bosa 08": "Consorcio Hospital Bosa 08",
}


class ExtractorPersonalFicha:
    sheet_name = "Ficha"
    FILA_INICIO = 266
    FILA_FIN = 278

    def __init__(self, workbook: Workbook):
        self.ws = workbook[self.sheet_name]

    def _normalizar_empresa(self, valor) -> str | None:
        if not valor or not isinstance(valor, str):
            return None
        clave = valor.strip().lower()
        return EMPRESA_NORMALIZACION.get(clave)

    def extraer(self) -> list[RegistroPersonal]:
        out: list[RegistroPersonal] = []
        ultima_empresa: str | None = None
        for r in range(self.FILA_INICIO, self.FILA_FIN + 1):
            empresa_raw = self.ws.cell(r, 1).value
            rol = self.ws.cell(r, 6).value
            cantidad = self.ws.cell(r, 14).value

            if not isinstance(cantidad, (int, float)) or cantidad <= 0:
                continue

            empresa_norm = self._normalizar_empresa(empresa_raw)
            if empresa_norm is not None:
                ultima_empresa = empresa_norm
            else:
                empresa_norm = ultima_empresa or EMPRESA_VIRTUAL

            out.append(
                RegistroPersonal(
                    empresa_canonica=empresa_norm,
                    rol_servicio=str(rol).strip() if rol else "",
                    cantidad=int(cantidad),
                )
            )
        return out

