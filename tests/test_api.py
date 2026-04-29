from __future__ import annotations

from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from apps.api.tiempo_filtros import mensaje_si_rango_fechas_invalido
from apps.core.models import DimGrafico, DimTiempo, FactGraficoSemanal


class APITests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="u", password="p")

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_dashboard_resumen(self):
        r = self.client.get("/api/dashboard/resumen/")
        assert r.status_code == 200
        assert "ocupacion" in r.data

    def test_ocupacion_list(self):
        r = self.client.get("/api/ocupacion/")
        assert r.status_code == 200

    def test_graficos_list(self):
        r = self.client.get("/api/graficos/")
        assert r.status_code == 200

    def test_versiones_list(self):
        r = self.client.get("/api/versiones/")
        assert r.status_code == 200

    def test_simulacion_no_persiste(self):
        r = self.client.post("/api/simulacion/calcular/", {"delta_camas_disponibles": 1, "delta_camas_ocupadas": 1}, format="json")
        assert r.status_code == 200

    def test_mensaje_si_rango_fechas_invalido(self):
        msg = mensaje_si_rango_fechas_invalido(date(2026, 1, 3), date(2025, 12, 19))
        assert msg is not None
        assert "Rango de fechas" in msg
        assert mensaje_si_rango_fechas_invalido(date(2026, 1, 3), date(2026, 1, 3)) is None
        assert mensaje_si_rango_fechas_invalido(None, date(2026, 1, 1)) is None

    def test_dashboard_resumen_rango_fechas_invalido(self):
        r = self.client.get(
            "/api/dashboard/resumen/",
            {"fecha_desde": "2026-01-03", "fecha_hasta": "2025-12-19"},
        )
        assert r.status_code == 400
        assert "Rango de fechas" in str(r.data.get("detail", ""))

    def test_ocupacion_rango_fechas_invalido(self):
        r = self.client.get(
            "/api/ocupacion/",
            {"fecha_desde": "2026-02-01", "fecha_hasta": "2026-01-01"},
        )
        assert r.status_code == 400
        assert "Rango de fechas" in str(r.data.get("detail", ""))

    def test_avisos_por_origen_rango_fechas_invalido(self):
        r = self.client.get(
            "/api/avisos/por-origen/",
            {"fecha_desde": "2026-03-01", "fecha_hasta": "2026-01-01"},
        )
        assert r.status_code == 400

    def test_graficos_datos_rango_fechas_invalido(self):
        lst = self.client.get("/api/graficos/")
        assert lst.status_code == 200
        if not lst.data:
            self.skipTest("sin dim_grafico")
        codigo = lst.data[0]["codigo"]
        r = self.client.get(
            f"/api/graficos/{codigo}/datos/",
            {"fecha_desde": "2026-02-10", "fecha_hasta": "2026-02-01"},
        )
        assert r.status_code == 400

    def test_graficos_datos_filtra_por_semana_fact_grafico_semanal(self):
        """Varias cargas semanales: /datos/ debe leer el snapshot de la semana del filtro."""
        g = DimGrafico.objects.create(
            codigo="grafico_test_api_z",
            nombre="G test",
            es_activo=True,
            config={},
        )
        t1 = DimTiempo.objects.create(
            year=2026,
            semana_iso=2,
            fecha_inicio=date(2026, 1, 5),
            fecha_fin=date(2026, 1, 11),
            metadata={},
        )
        t2 = DimTiempo.objects.create(
            year=2026,
            semana_iso=3,
            fecha_inicio=date(2026, 1, 12),
            fecha_fin=date(2026, 1, 18),
            metadata={},
        )
        cfg1 = {
            "source": "excel_charts",
            "series": [{"label": "L", "data": [{"x": "A", "y": 1.0}], "renderAs": "bar", "yAxisID": "y"}],
        }
        cfg2 = {
            "source": "excel_charts",
            "series": [{"label": "L", "data": [{"x": "A", "y": 9.0}], "renderAs": "bar", "yAxisID": "y"}],
        }
        FactGraficoSemanal.objects.create(tiempo=t1, grafico=g, config=cfg1)
        FactGraficoSemanal.objects.create(tiempo=t2, grafico=g, config=cfg2)

        r = self.client.get(
            f"/api/graficos/{g.codigo}/datos/",
            {"fecha_desde": "2026-01-05", "fecha_hasta": "2026-01-10"},
        )
        assert r.status_code == 200
        assert r.data["series"][0]["data"][0]["y"] == "1.000"

        r2 = self.client.get(
            f"/api/graficos/{g.codigo}/datos/",
            {"fecha_desde": "2026-01-12", "fecha_hasta": "2026-01-18"},
        )
        assert r2.status_code == 200
        assert r2.data["series"][0]["data"][0]["y"] == "9.000"

        r3 = self.client.get(
            f"/api/graficos/{g.codigo}/datos/",
            {"fecha_desde": "2026-01-05", "fecha_hasta": "2026-01-18"},
        )
        assert r3.status_code == 200
        assert r3.data["series"][0]["data"][0]["y"] == "9.000"

    def test_simulacion_rango_fechas_invalido(self):
        r = self.client.post(
            "/api/simulacion/calcular/",
            {
                "fecha_desde": "2026-05-01",
                "fecha_hasta": "2026-01-09",
                "delta_camas_disponibles": 0,
                "delta_camas_ocupadas": 0,
            },
            format="json",
        )
        assert r.status_code == 400
        assert "fecha_hasta" in r.data
        err = r.data["fecha_hasta"]
        assert any("Rango de fechas" in str(x) for x in (err if isinstance(err, list) else [err]))

