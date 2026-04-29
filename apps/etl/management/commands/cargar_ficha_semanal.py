from __future__ import annotations

import hashlib
import logging
from datetime import date

from django.core.management.base import BaseCommand

logger = logging.getLogger(__name__)

from apps.etl.extractors import ExtractorCalculoOcupacion, ExtractorGraficas
from apps.etl.loaders import load_ficha_semanal, sha256_bytes
from apps.etl.transformers import transform_graficas, transform_ocupacion


def _parse_date(s: str) -> date:
    return date.fromisoformat(s)


class Command(BaseCommand):
    help = "Carga una ficha semanal desde Excel (ETL Kimball)."

    def add_arguments(self, parser):
        parser.add_argument("--xlsx", required=True, help="Ruta al archivo .xlsx (ej: uploads/archivo.xlsx)")
        parser.add_argument("--year", required=True, type=int, help="Año ISO de la semana")
        parser.add_argument("--semana-iso", required=True, type=int, help="Semana ISO (1-53)")
        parser.add_argument("--fecha-inicio", required=True, help="YYYY-MM-DD")
        parser.add_argument("--fecha-fin", required=True, help="YYYY-MM-DD")
        parser.add_argument(
            "--con-adenda",
            action="store_true",
            default=False,
            help="Activa los extractores de la adenda 01 (avisos detallados, personal, áreas).",
        )

    def handle(self, *args, **options):
        xlsx_path = options["xlsx"]
        year = int(options["year"])
        semana_iso = int(options["semana_iso"])
        fecha_inicio = _parse_date(options["fecha_inicio"])
        fecha_fin = _parse_date(options["fecha_fin"])

        # Hash por hoja (para versionamiento): usamos bytes de valores leídos por openpyxl
        # para ser deterministas sin depender de estilos.
        import openpyxl

        wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
        sheet_hashes: dict[str, str] = {}
        for name in wb.sheetnames:
            ws = wb[name]
            h = hashlib.sha256()
            # muestreo determinista: primeras 200 filas x 50 columnas (suficiente para versionamiento operativo)
            for row in ws.iter_rows(min_row=1, max_row=200, min_col=1, max_col=50, values_only=True):
                for v in row:
                    b = ("" if v is None else str(v)).encode("utf-8", errors="ignore")
                    h.update(b)
                    h.update(b"\x1f")
                h.update(b"\x1e")
            sheet_hashes[name] = h.hexdigest()

        ocup_raw = ExtractorCalculoOcupacion().extract(xlsx_path)
        gra_raw = []
        try:
            gra_raw = ExtractorGraficas().extract(xlsx_path)
        except Exception:
            logger.exception(
                "ExtractorGraficas: no se pudieron leer gráficos de la hoja GRAFICAS (se cargará ocupación igualmente)."
            )
            gra_raw = []

        ocup = transform_ocupacion(ocup_raw)
        gra = transform_graficas(gra_raw)

        result = load_ficha_semanal(
            xlsx_path=xlsx_path,
            year=year,
            semana_iso=semana_iso,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            sheet_hashes=sheet_hashes,
            ocupacion_rows=ocup,
            graficas_rows=gra,
        )

        if options["con_adenda"]:
            from apps.core.models import DimArchivo, DimHojaVersion, DimTiempo
            from apps.etl.loaders import sha256_file
            from apps.etl.loaders_adenda import cargar_adenda

            def _next_version(archivo: DimArchivo, nombre_hoja: str) -> int:
                last = (
                    DimHojaVersion.objects.filter(archivo=archivo, nombre_hoja=nombre_hoja)
                    .order_by("-version")
                    .values_list("version", flat=True)
                    .first()
                )
                return int(last or 0) + 1

            def _get_or_create_hoja_version(archivo: DimArchivo, nombre_hoja: str) -> DimHojaVersion | None:
                hoja_sha = sheet_hashes.get(nombre_hoja)
                if not hoja_sha:
                    return None
                vigente = DimHojaVersion.objects.filter(archivo=archivo, nombre_hoja=nombre_hoja, es_vigente=True).first()
                if vigente and vigente.hoja_sha256 == hoja_sha:
                    return vigente
                if vigente:
                    DimHojaVersion.objects.filter(pk=vigente.pk).update(es_vigente=False)
                return DimHojaVersion.objects.create(
                    archivo=archivo,
                    nombre_hoja=nombre_hoja,
                    version=_next_version(archivo, nombre_hoja),
                    hoja_sha256=hoja_sha,
                    es_vigente=True,
                )

            # Reabrir workbook para extractores de adenda
            workbook = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)

            file_sha = sha256_file(xlsx_path)
            archivo = DimArchivo.objects.filter(sha256=file_sha).first()
            tiempo = DimTiempo.objects.filter(year=year, semana_iso=semana_iso).first()

            if archivo and tiempo:
                hv_ficha = _get_or_create_hoja_version(archivo, "Ficha")
                hv_calculo = _get_or_create_hoja_version(archivo, "Cálculo")

                if hv_ficha and hv_calculo:
                    self.stdout.write(self.style.NOTICE("Aplicando adenda 01..."))
                    cargar_adenda(
                        workbook,
                        hoja_version_ficha=hv_ficha,
                        hoja_version_calculo=hv_calculo,
                        tiempo=tiempo,
                    )
                    self.stdout.write(self.style.SUCCESS("Adenda 01 aplicada correctamente."))

        self.stdout.write(self.style.SUCCESS("Carga finalizada"))
        self.stdout.write(f"archivo_id={result.archivo_id}")
        self.stdout.write(f"hojas_versionadas={result.hojas_versionadas}")
        self.stdout.write(f"inserted_ocupacion={result.inserted_ocupacion}")
        self.stdout.write(f"inserted_graficos={result.inserted_graficos}")
        self.stdout.write(f"grafico_facts_upsert={result.grafico_facts_upsert}")

