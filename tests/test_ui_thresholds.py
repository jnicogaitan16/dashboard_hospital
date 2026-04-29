import re


def _classes_for_pct(pct: float) -> set[str]:
    """
    Replica la lógica de umbrales del KPI en `ejecutivo.html`:
    - < 70 => verde (hb-kpi-ok)
    - 70..95 => amarillo (hb-kpi-warn)
    - >= 95 => alerta roja vibrante (hb-alert-umbral)
    """
    classes = set()
    if pct >= 95.0:
        classes.add("hb-alert-umbral")
    elif pct >= 70.0:
        classes.add("hb-kpi-warn")
    else:
        classes.add("hb-kpi-ok")
    return classes


def test_kpi_threshold_logic():
    assert _classes_for_pct(0.0) == {"hb-kpi-ok"}
    assert _classes_for_pct(69.999) == {"hb-kpi-ok"}
    assert _classes_for_pct(70.0) == {"hb-kpi-warn"}
    assert _classes_for_pct(94.999) == {"hb-kpi-warn"}
    assert _classes_for_pct(95.0) == {"hb-alert-umbral"}
    assert _classes_for_pct(120.0) == {"hb-alert-umbral"}


def test_template_contains_expected_classes():
    path = "apps/dashboard/templates/dashboard/ejecutivo.html"
    with open(path, "r", encoding="utf-8") as f:
        s = f.read()
    for cls in ["hb-kpi-ok", "hb-kpi-warn", "hb-alert-umbral"]:
        assert cls in s
    # Asegura que el umbral de alerta sea 95.0 (no 88.0)
    assert re.search(r"pctNum\s*>=\s*95\.0", s)

