from __future__ import annotations

from datetime import date
from pathlib import Path

from django.test import TestCase

from apps.core.models import DimArchivo, DimHojaVersion
from apps.etl.extractors import ExtractorCalculoOcupacion
from apps.etl.loaders import load_ficha_semanal
from apps.etl.transformers import transform_ocupacion


class VersionamientoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.xlsx_path = str(
            Path(__file__).resolve().parent.parent
            / "uploads"
            / "Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx"
        )

    def _sheet_hashes(self):
        import openpyxl, hashlib

        wb = openpyxl.load_workbook(self.xlsx_path, read_only=True, data_only=True)
        sheet_hashes = {}
        for name in wb.sheetnames:
            ws = wb[name]
            h = hashlib.sha256()
            for row in ws.iter_rows(min_row=1, max_row=200, min_col=1, max_col=50, values_only=True):
                for cell in row:
                    b = ("" if cell is None else str(cell)).encode("utf-8", errors="ignore")
                    h.update(b); h.update(b"\x1f")
                h.update(b"\x1e")
            sheet_hashes[name] = h.hexdigest()
        return sheet_hashes

    def test_duplicate_file_does_not_duplicate_dim_archivo(self):
        sheet_hashes = self._sheet_hashes()
        ocup = transform_ocupacion(ExtractorCalculoOcupacion().extract(self.xlsx_path))
        load_ficha_semanal(
            xlsx_path=self.xlsx_path,
            year=2026,
            semana_iso=1,
            fecha_inicio=date(2026, 1, 3),
            fecha_fin=date(2026, 1, 9),
            sheet_hashes=sheet_hashes,
            ocupacion_rows=ocup,
            graficas_rows=[],
        )
        load_ficha_semanal(
            xlsx_path=self.xlsx_path,
            year=2026,
            semana_iso=1,
            fecha_inicio=date(2026, 1, 3),
            fecha_fin=date(2026, 1, 9),
            sheet_hashes=sheet_hashes,
            ocupacion_rows=ocup,
            graficas_rows=[],
        )
        assert DimArchivo.objects.count() == 1

    def test_dim_hoja_version_es_vigente_unique_per_archivo_hoja(self):
        sheet_hashes = self._sheet_hashes()
        ocup = transform_ocupacion(ExtractorCalculoOcupacion().extract(self.xlsx_path))
        load_ficha_semanal(
            xlsx_path=self.xlsx_path,
            year=2026,
            semana_iso=1,
            fecha_inicio=date(2026, 1, 3),
            fecha_fin=date(2026, 1, 9),
            sheet_hashes=sheet_hashes,
            ocupacion_rows=ocup,
            graficas_rows=[],
        )
        archivo = DimArchivo.objects.get()
        # Para cada hoja debe haber máximo 1 vigente
        for nombre_hoja in DimHojaVersion.objects.filter(archivo=archivo).values_list("nombre_hoja", flat=True).distinct():
            assert DimHojaVersion.objects.filter(archivo=archivo, nombre_hoja=nombre_hoja, es_vigente=True).count() == 1

