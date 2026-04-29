"""Tabla SERVICIO URGENCIAS: override cuando el chart Excel duplica DISP/OCUP."""

import pytest
from openpyxl import Workbook

from apps.etl.extractors import (
    GraficoSerieRow,
    _grafico_rows_override_desde_tabla_urgencias,
    _servicio_urgencias_tabla_map,
    _servicio_urgencias_tabla_por_coincidencia_etiquetas,
    _servicio_urgencias_tabla_resolver,
)


def test_servicio_urgencias_tabla_map_tabla_al_extremo_derecho():
    """Analogía columnas U–W: ws.max_column bajo no debe impedir detectar cabeceras."""
    wb = Workbook()
    ws = wb.active
    hdr = 5
    ws.cell(row=hdr, column=21, value="DESCRIPCIÓN")
    ws.cell(row=hdr, column=22, value="DISPONIBLE POR INFRAESTRUCTURA")
    ws.cell(row=hdr, column=23, value="OCUPACIÓN DADA LA SUBRED SUROCCIDENTE")

    ws.cell(row=hdr + 1, column=21, value="Consultorio de valoración adultos")
    ws.cell(row=hdr + 1, column=22, value=4)
    ws.cell(row=hdr + 1, column=23, value=2)

    m = _servicio_urgencias_tabla_map(ws)
    assert m is not None
    assert m["consultorio de valoración adultos"] == (4.0, 2.0)


def test_servicio_urgencias_tabla_sin_texto_descripcion_en_header():
    """Solo cabeceras de métricas: descripción queda en la columna inmediatamente a la izquierda."""
    wb = Workbook()
    ws = wb.active
    hdr = 5
    ws.cell(row=hdr, column=22, value="DISPONIBLE POR INFRAESTRUCTURA")
    ws.cell(row=hdr, column=23, value="OCUPACIÓN DADA LA SUBRED SUROCCIDENTE")

    ws.cell(row=hdr + 1, column=21, value="Consultorio de valoración adultos")
    ws.cell(row=hdr + 1, column=22, value=4)
    ws.cell(row=hdr + 1, column=23, value=2)

    m = _servicio_urgencias_tabla_map(ws)
    assert m is not None
    assert m["consultorio de valoración adultos"] == (4.0, 2.0)


def test_servicio_urgencias_tabla_map_basico():
    wb = Workbook()
    ws = wb.active

    ws["B5"] = "DESCRIPCIÓN"
    ws["C5"] = "DISPONIBLE POR INFRAESTRUCTURA"
    ws["D5"] = "OCUPACIÓN DADA LA SUBRED SUROCCIDENTE"

    ws["B6"] = "Consultorio de valoración adultos"
    ws["C6"] = 4
    ws["D6"] = 2

    ws["B7"] = "Triage adultos"
    ws["C7"] = 3
    ws["D7"] = 3

    m = _servicio_urgencias_tabla_map(ws)

    assert m is not None
    assert m["consultorio de valoración adultos"] == (4.0, 2.0)
    assert m["triage adultos"] == (3.0, 3.0)


def test_coincidencia_etiqueta_ambigua_prefiere_fila_con_ocupacion_parcial():
    """Dos celdas con la misma descripción: (4,4) erróneo arriba vs (4,1) tabla real abajo."""
    wb = Workbook()
    ws = wb.active

    ws.cell(row=3, column=5, value="Consultorio de valoración adultos")
    ws.cell(row=3, column=6, value=4)
    ws.cell(row=3, column=7, value=4)

    ws.cell(row=9, column=5, value="Consultorio de valoración adultos")
    ws.cell(row=9, column=6, value=4)
    ws.cell(row=9, column=7, value=1)

    m = _servicio_urgencias_tabla_por_coincidencia_etiquetas(ws, ["Consultorio de valoración adultos"])
    assert m["consultorio de valoración adultos"] == (4.0, 1.0)


def test_resolver_encuentra_por_coincidencia_de_etiqueta_sin_depender_del_header():
    """Tabla dispersa en la hoja (otra zona); fila tipo encabezado no debe ser la primera coincidencia global."""
    wb = Workbook()
    ws = wb.active

    ws.cell(row=40, column=21, value="Consultorio de valoración adultos")
    ws.cell(row=40, column=22, value=4)
    ws.cell(row=40, column=23, value=2)

    m = _servicio_urgencias_tabla_resolver(
        ws,
        ["Consultorio de valoración adultos"],
    )

    assert m is not None
    assert m["consultorio de valoración adultos"] == (4.0, 2.0)


def test_override_reemplaza_ocup_pct_desde_tabla():
    wb = Workbook()
    ws = wb.active

    ws["B5"] = "DESCRIPCIÓN"
    ws["C5"] = "DISPONIBLE POR INFRAESTRUCTURA"
    ws["D5"] = "OCUPACIÓN DADA LA SUBRED SUROCCIDENTE"

    ws["B6"] = "Consultorio de valoración adultos"
    ws["C6"] = 4
    ws["D6"] = 2

    title = "SERVICIO URGENCIAS"

    entrada = [
        GraficoSerieRow(
            sheet_name="GRAFICAS ",
            chart_title=title,
            chart_index=1,
            chart_kind="BarChart",
            chart_grouping="clustered",
            serie_name="SERVICIO URGENCIAS DISPONIBLE POR INFRAESTRUCTURA",
            categoria="Consultorio de valoración adultos",
            valor=4.0,
        ),
        GraficoSerieRow(
            sheet_name="GRAFICAS ",
            chart_title=title,
            chart_index=1,
            chart_kind="BarChart",
            chart_grouping="clustered",
            serie_name="SERVICIO URGENCIAS OCUPACIÓN DADA LA SUBRED SUROCCIDENTE",
            categoria="Consultorio de valoración adultos",
            valor=4.0,
        ),
        GraficoSerieRow(
            sheet_name="GRAFICAS ",
            chart_title=title,
            chart_index=1,
            chart_kind="BarChart",
            chart_grouping="clustered",
            serie_name="SERVICIO URGENCIAS % DE OCUPACIÓN",
            categoria="Consultorio de valoración adultos",
            valor=100.0,
        ),
    ]

    salida = _grafico_rows_override_desde_tabla_urgencias(
        ws, title, 1, "BarChart", "clustered", "GRAFICAS ", entrada
    )

    assert salida[0].valor == 4.0
    assert salida[1].valor == pytest.approx(2.0)
    assert salida[2].valor == pytest.approx(50.0)
