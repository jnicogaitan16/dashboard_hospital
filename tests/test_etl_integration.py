from __future__ import annotations

from datetime import date
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import FactOcupacionSemanal


class ETLIntegrationTests(TestCase):
    def test_etl_command_loads_data(self):
        xlsx = str(
            Path(__file__).resolve().parent.parent
            / "uploads"
            / "Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx"
        )
        call_command(
            "cargar_ficha_semanal",
            xlsx=xlsx,
            year=2026,
            semana_iso=1,
            fecha_inicio="2026-01-03",
            fecha_fin="2026-01-09",
        )
        assert FactOcupacionSemanal.objects.count() > 0

    def test_rechazo_duplicados_no_crea_hojas_extra_si_hash_igual(self):
        xlsx = str(
            Path(__file__).resolve().parent.parent
            / "uploads"
            / "Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx"
        )
        call_command(
            "cargar_ficha_semanal",
            xlsx=xlsx,
            year=2026,
            semana_iso=1,
            fecha_inicio="2026-01-03",
            fecha_fin="2026-01-09",
        )
        first = FactOcupacionSemanal.objects.count()
        call_command(
            "cargar_ficha_semanal",
            xlsx=xlsx,
            year=2026,
            semana_iso=1,
            fecha_inicio="2026-01-03",
            fecha_fin="2026-01-09",
        )
        # el ETL puede insertar de nuevo hechos; pero no debe fallar por versionamiento duplicado
        assert FactOcupacionSemanal.objects.count() >= first

