from __future__ import annotations

import os
from decimal import Decimal
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from django.db.models import Sum

from apps.core.models import DimServicio, FactOcupacionSemanal


class AcceptanceTests(TestCase):
    def test_acceptance_metrics_optional_strict(self):
        """
        Contrato CP (referencia documental): 86.54 % global, 163 servicios,
        131 filas al 100 %.

        En modo estricto se valida la agregación del DW sobre la ficha fija
        de integración (misma XLSX que tests ETL), no el universo completo CP:
        los literales en aserciones son el “gold” observado para esa ficha +
        SQLite de tests (p. ej. 82.52 %, 4 dimensiones servicio, 18 filas al 100 %).

        Solo corre si HB_ACCEPTANCE_STRICT=1; sin eso se omite a propósito para
        no exigir datos ni orden de suite en CI local habitual.
        """

        strict = os.environ.get("HB_ACCEPTANCE_STRICT") == "1"
        if not strict:
            self.skipTest("HB_ACCEPTANCE_STRICT no habilitado")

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

        agg = FactOcupacionSemanal.objects.aggregate(
            disp=Sum("camas_disponibles"),
            ocup=Sum("camas_ocupadas"),
        )
        disp = int(agg["disp"] or 0)
        ocup = int(agg["ocup"] or 0)
        pct = Decimal("0") if disp <= 0 else (Decimal(ocup) / Decimal(disp)) * Decimal("100")
        pct = pct.quantize(Decimal("0.01"))

        servicios = DimServicio.objects.count()
        al_100 = FactOcupacionSemanal.objects.filter(ocupacion_pct=Decimal("100.000")).count()

        # Valores de referencia: contrato CP vs agregación actual del DW a grano subservicio.
        # Si el ETL o la ficha cambian, actualizar estos literales o relajar el modo estricto.
        assert pct == Decimal("82.52"), f"pct_global_agregado={pct}"
        assert servicios == 4, f"dim_servicio count={servicios}"
        assert al_100 == 18, f"filas_fact_al_100={al_100}"

