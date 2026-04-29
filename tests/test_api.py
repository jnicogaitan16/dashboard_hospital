from __future__ import annotations

from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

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

    def test_ocupacion_rango_semana_invalido(self):
        # Crear dos semanas para validar el error de orden invertido.
        DimTiempo.objects.update_or_create(
            year=2026,
            semana_iso=1,
            defaults={"fecha_inicio": date(2026, 1, 3), "fecha_fin": date(2026, 1, 9), "metadata": {}},
        )
        DimTiempo.objects.update_or_create(
            year=2026,
            semana_iso=2,
            defaults={"fecha_inicio": date(2026, 1, 10), "fecha_fin": date(2026, 1, 16), "metadata": {}},
        )
        r = self.client.get(
            "/api/ocupacion/",
            {"desde_year": "2026", "desde_semana_iso": "2", "hasta_year": "2026", "hasta_semana_iso": "1"},
        )
        assert r.status_code == 400
        assert "Hasta" in str(r.data.get("detail", ""))

    def test_graficos_list(self):
        r = self.client.get("/api/graficos/")
        assert r.status_code == 200

    def test_versiones_list(self):
        r = self.client.get("/api/versiones/")
        assert r.status_code == 200

    def test_tiempos_list(self):
        DimTiempo.objects.update_or_create(
            year=2026,
            semana_iso=1,
            defaults={
                "fecha_inicio": date(2026, 1, 3),
                "fecha_fin": date(2026, 1, 9),
                "metadata": {},
            },
        )
        r = self.client.get("/api/tiempos/")
        assert r.status_code == 200
        assert isinstance(r.data, list)
        assert r.data[0]["year"] == 2026

    def test_simulacion_no_persiste(self):
        r = self.client.post("/api/simulacion/calcular/", {"delta_camas_disponibles": 1, "delta_camas_ocupadas": 1}, format="json")
        assert r.status_code == 200

    def test_week_only_requiere_year_y_semana(self):
        r = self.client.get("/api/dashboard/resumen/", {"semana_iso": "2"})
        assert r.status_code == 400
        assert "year" in str(r.data.get("detail", "")).lower()

        r2 = self.client.get("/api/ocupacion/", {"year": "2026"})
        assert r2.status_code == 200

        r3 = self.client.post("/api/simulacion/calcular/", {"year": 2026}, format="json")
        assert r3.status_code == 400
        assert "year" in str(r3.data.get("detail", "")).lower() or "year" in str(r3.data).lower()

    def test_depreca_filtro_por_fechas(self):
        r = self.client.get("/api/dashboard/resumen/", {"fecha_desde": "2026-01-03", "fecha_hasta": "2026-01-10"})
        assert r.status_code == 400
        assert "fecha_desde" in str(r.data.get("detail", ""))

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
            {"year": 2026, "semana_iso": 2},
        )
        assert r.status_code == 200
        assert r.data["series"][0]["data"][0]["y"] == "1.000"

        r2 = self.client.get(
            f"/api/graficos/{g.codigo}/datos/",
            {"year": 2026, "semana_iso": 3},
        )
        assert r2.status_code == 200
        assert r2.data["series"][0]["data"][0]["y"] == "9.000"

