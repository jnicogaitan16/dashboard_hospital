from __future__ import annotations

from pathlib import Path

import pytest
from django.core.management import call_command


@pytest.fixture(scope="session")
def ficha_cargada(django_db_setup, django_db_blocker):
    repo_root = Path(__file__).resolve().parents[1]
    xlsx = repo_root / "uploads" / "Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx"
    with django_db_blocker.unblock():
        call_command(
            "cargar_ficha_semanal",
            xlsx=str(xlsx),
            year=2026,
            semana_iso=1,
            fecha_inicio="2026-01-03",
            fecha_fin="2026-01-09",
            con_adenda=True,
        )
    return True

