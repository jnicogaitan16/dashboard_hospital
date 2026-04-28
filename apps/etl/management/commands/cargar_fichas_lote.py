from __future__ import annotations

from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.etl.lote_utils import inferir_periodo_desde_nombre_archivo


class Command(BaseCommand):
    help = "Carga todas las fichas .xlsx de un directorio (deriva fechas y semana ISO desde el nombre)."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default="uploads", help="Directorio con los .xlsx (default: uploads)")
        parser.add_argument("--con-adenda", action="store_true", default=False, help="Activa la Adenda 01 en cada carga.")
        parser.add_argument("--solo", default="", help="Filtro substring opcional (solo archivos que contengan este texto).")

    def handle(self, *args, **options):
        base_dir = Path(options["dir"]).expanduser()
        if not base_dir.is_absolute():
            base_dir = Path.cwd() / base_dir
        if not base_dir.exists():
            raise SystemExit(f"No existe el directorio: {base_dir}")

        solo = (options.get("solo") or "").strip()
        con_adenda = bool(options.get("con_adenda"))

        files = sorted(base_dir.glob("*.xlsx"))
        files = [f for f in files if not f.name.startswith("~$")]
        if solo:
            files = [f for f in files if solo.lower() in f.name.lower()]

        if not files:
            self.stdout.write(self.style.WARNING("No hay .xlsx para cargar."))
            return

        ok = 0
        skipped = 0
        failed = 0

        for f in files:
            periodo = inferir_periodo_desde_nombre_archivo(f.name)
            if periodo is None:
                skipped += 1
                self.stdout.write(self.style.WARNING(f"SKIP: no pude inferir fechas desde '{f.name}'"))
                continue

            self.stdout.write(self.style.NOTICE(f"Cargando: {f.name} ({periodo.fecha_inicio} → {periodo.fecha_fin})"))
            try:
                call_command(
                    "cargar_ficha_semanal",
                    xlsx=str(f),
                    year=periodo.year_iso,
                    semana_iso=periodo.semana_iso,
                    fecha_inicio=periodo.fecha_inicio.isoformat(),
                    fecha_fin=periodo.fecha_fin.isoformat(),
                    con_adenda=con_adenda,
                )
                ok += 1
            except Exception as e:
                failed += 1
                self.stdout.write(self.style.ERROR(f"ERROR: {f.name}: {e}"))

        self.stdout.write(self.style.SUCCESS(f"Finalizado. OK={ok} SKIP={skipped} ERROR={failed}"))

