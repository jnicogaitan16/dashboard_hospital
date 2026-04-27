from __future__ import annotations

import tempfile
from pathlib import Path

from django.test import SimpleTestCase
from openpyxl import Workbook

from apps.etl.extractors import ExtractorCalculoOcupacion


def _build_minimal_duplicate_u_code_xlsx(path: Path) -> None:
    """Dos bloques con el mismo código U (como U-2.4.8. en la ficha real)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Cálculo Ocupación"
    ws.cell(2, 2, "Descripción")
    ws.cell(2, 3, "HABILITADO")
    ws.cell(2, 4, "EN OPERACIÓN")
    ws.cell(2, 5, "OCUPACIÓN")
    ws.cell(2, 6, "PORCENTAJE")
    # Bloque 1
    ws.cell(3, 2, "U-2.4.8.")
    ws.cell(3, 3, "Cuidados intensivos adultos")
    ws.cell(3, 6, 0.5)
    ws.cell(4, 2, "Descripción")
    ws.cell(4, 3, "HABILITADO")
    ws.cell(5, 2, "UCI Adultos")
    ws.cell(5, 3, 12)
    ws.cell(5, 4, 12)
    ws.cell(5, 5, 6)
    ws.cell(5, 6, 0.5)
    # Bloque 2 (mismo código)
    ws.cell(7, 2, "U-2.4.8.")
    ws.cell(7, 3, "Cuidados intermedio adultos")
    ws.cell(7, 6, 0.75)
    ws.cell(8, 2, "Descripción")
    ws.cell(9, 2, "UCI Adultos")
    ws.cell(9, 3, 8)
    ws.cell(9, 4, 8)
    ws.cell(9, 5, 6)
    ws.cell(9, 6, 0.75)
    wb.save(path)
    wb.close()


class ExtractorCalculoOcupacionTests(SimpleTestCase):
    def test_merge_duplicate_codigo_dos_bloques_ratio_sobre_totales(self):
        """62,5 % sería promedio de 50 % y 75 %; el total debe ser 12/20 = 60 %."""
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            p = Path(tmp.name)
        try:
            _build_minimal_duplicate_u_code_xlsx(p)
            rows = ExtractorCalculoOcupacion().extract(str(p))
            u = [r for r in rows if r.codigo_subservicio == "U-2.4.8."]
            self.assertEqual(len(u), 1)
            self.assertAlmostEqual(u[0].porcentaje_ocupacion or 0, 0.6)
            self.assertEqual(u[0].habilitado, 20.0)
            self.assertEqual(u[0].en_operacion, 20.0)
            self.assertEqual(u[0].ocupacion, 12.0)
            self.assertIn("intensivos", u[0].nombre_subservicio.lower())
            self.assertIn("intermedio", u[0].nombre_subservicio.lower())
        finally:
            p.unlink(missing_ok=True)
