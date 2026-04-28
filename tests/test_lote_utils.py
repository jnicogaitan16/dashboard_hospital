from datetime import date

from apps.etl.lote_utils import inferir_periodo_desde_nombre_archivo


def test_inferir_periodo_desde_nombre_archivo_variantes():
    p1 = inferir_periodo_desde_nombre_archivo("Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx")
    assert p1 is not None
    assert p1.fecha_inicio == date(2026, 1, 3)
    assert p1.fecha_fin == date(2026, 1, 9)

    p2 = inferir_periodo_desde_nombre_archivo("Ficha Etapa Operativa del 14 al 20 febrero de 2026.xlsx")
    assert p2 is not None
    assert p2.fecha_inicio == date(2026, 2, 14)
    assert p2.fecha_fin == date(2026, 2, 20)

    p3 = inferir_periodo_desde_nombre_archivo("Ficha Etapa Operativa del 7al 13 de marzo de 2026.xlsx")
    assert p3 is not None
    assert p3.fecha_inicio == date(2026, 3, 7)
    assert p3.fecha_fin == date(2026, 3, 13)

