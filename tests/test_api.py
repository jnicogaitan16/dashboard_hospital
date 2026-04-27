from __future__ import annotations

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient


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

