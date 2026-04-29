from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path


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
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


@dataclass(frozen=True)
class Parsed:
    xlsx: Path
    year: int
    semana_iso: int
    fecha_inicio: date
    fecha_fin: date


# Soporta formatos observados:
# - "del 3 de enero al 9 de enero de 2026"
# - "del 21 al 27 de marzo de 2026"
# - "del 7al 13 de marzo de 2026"
FILENAME_RE = re.compile(
    r"Ficha Etapa Operativa del\s+"
    r"(?P<d1>\d{1,2})\s*(?:de)?\s*(?P<mes1>[A-Za-záéíóúñÁÉÍÓÚÑ]+)?\s*"
    r"(?:al|a)\s*(?P<d2>\d{1,2})\s*(?:de)?\s*(?P<mes2>[A-Za-záéíóúñÁÉÍÓÚÑ]+)?\s*"
    r"(?:de)?\s*(?P<year>\d{4})",
    re.IGNORECASE,
)


def parse_filename(xlsx: Path) -> Parsed | None:
    m = FILENAME_RE.search(xlsx.name)
    if not m:
        return None
    d1 = int(m.group("d1"))
    d2 = int(m.group("d2"))
    mes1 = (m.group("mes1") or "").strip().lower()
    mes2 = (m.group("mes2") or "").strip().lower()
    mes_ini = MESES.get(mes1) if mes1 else None
    mes_fin = MESES.get(mes2) if mes2 else None
    if mes_ini is None and mes_fin is None:
        return None
    if mes_ini is None:
        mes_ini = mes_fin
    if mes_fin is None:
        mes_fin = mes_ini
    y = int(m.group("year"))
    fi = date(y, int(mes_ini), d1)
    ff = date(y, int(mes_fin), d2)
    iso = fi.isocalendar()
    return Parsed(xlsx=xlsx, year=int(iso.year), semana_iso=int(iso.week), fecha_inicio=fi, fecha_fin=ff)


def main() -> int:
    repo = Path(__file__).resolve().parents[1]
    uploads = repo / "uploads"
    py = repo / ".venv" / "bin" / "python"
    manage = repo / "manage.py"

    if not uploads.exists():
        print(f"No existe {uploads}", file=sys.stderr)
        return 2
    if not py.exists():
        print(f"No existe {py} (activa/crea tu venv)", file=sys.stderr)
        return 2
    if not manage.exists():
        print(f"No existe {manage}", file=sys.stderr)
        return 2

    xlsx_files = sorted([p for p in uploads.glob("*.xlsx") if not p.name.startswith("~$")])
    if not xlsx_files:
        print("No se encontraron .xlsx en uploads/")
        return 0

    parsed: list[Parsed] = []
    skipped: list[Path] = []
    for p in xlsx_files:
        info = parse_filename(p)
        if info is None:
            skipped.append(p)
        else:
            parsed.append(info)

    # Ordenar por fecha para recargar en secuencia.
    parsed.sort(key=lambda x: x.fecha_inicio)

    if skipped:
        print("Archivos ignorados (nombre no parseable):")
        for p in skipped:
            print(f" - {p.name}")
        print()

    for it in parsed:
        cmd = [
            str(py),
            str(manage),
            "cargar_ficha_semanal",
            "--xlsx",
            str(it.xlsx),
            "--year",
            str(it.year),
            "--semana-iso",
            str(it.semana_iso),
            "--fecha-inicio",
            it.fecha_inicio.isoformat(),
            "--fecha-fin",
            it.fecha_fin.isoformat(),
        ]
        print(f"\n==> Recargando {it.xlsx.name}")
        print(f"    year={it.year} semana_iso={it.semana_iso} {it.fecha_inicio}..{it.fecha_fin}")
        subprocess.run(cmd, check=True)

    print("\nOK: recarga finalizada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

