from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from unidecode import unidecode


MESES = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


@dataclass(frozen=True)
class PeriodoFicha:
    fecha_inicio: date
    fecha_fin: date

    @property
    def year_iso(self) -> int:
        return int(self.fecha_inicio.isocalendar().year)

    @property
    def semana_iso(self) -> int:
        return int(self.fecha_inicio.isocalendar().week)


_RE_RANGO = re.compile(
    r"del\s+(\d{1,2})\s*(?:de\s+)?([a-záéíóúñ]+)?\s*al\s+(\d{1,2})\s*(?:de\s+)?([a-záéíóúñ]+)\s+de\s+(\d{4})",
    re.IGNORECASE,
)


def inferir_periodo_desde_nombre_archivo(path: str | Path) -> PeriodoFicha | None:
    """
    Soporta nombres como:
    - '... del 3 de enero al 9 de enero de 2026.xlsx'
    - '... del 14 al 20 febrero de 2026.xlsx' (sin 'de' antes del mes inicial)
    - '... del 7al 13 de marzo de 2026.xlsx' (sin espacio antes de 'al')
    """
    s = unidecode(str(path))
    m = _RE_RANGO.search(s)
    if not m:
        return None

    d1 = int(m.group(1))
    mes1_raw = (m.group(2) or "").strip().lower()
    d2 = int(m.group(3))
    mes2_raw = (m.group(4) or "").strip().lower()
    y = int(m.group(5))

    if not mes1_raw:
        mes1_raw = mes2_raw

    mes1 = MESES.get(mes1_raw)
    mes2 = MESES.get(mes2_raw)
    if not mes1 or not mes2:
        return None

    return PeriodoFicha(fecha_inicio=date(y, mes1, d1), fecha_fin=date(y, mes2, d2))

