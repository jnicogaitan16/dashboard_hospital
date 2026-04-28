import pytest


@pytest.mark.django_db
class TestAdendaCargaCompleta:
    def test_CP13_total_registrados_es_168(self, ficha_cargada):
        from apps.core.models_adenda import FactAvisosDetalladoSemanal

        total = sum(a.num_registrados for a in FactAvisosDetalladoSemanal.objects.all())
        assert total == 168

    def test_CP14_total_atendidos_es_135(self, ficha_cargada):
        from apps.core.models_adenda import FactAvisosDetalladoSemanal

        total = sum(a.num_atendidos for a in FactAvisosDetalladoSemanal.objects.all())
        assert total == 135

    def test_CP15_total_pendientes_es_33(self, ficha_cargada):
        from apps.core.models_adenda import FactAvisosDetalladoSemanal

        total = sum(a.num_pendientes for a in FactAvisosDetalladoSemanal.objects.all())
        assert total == 33

    def test_CP16_mantenimiento_obras_68_36_32(self, ficha_cargada):
        from apps.core.models_adenda import FactAvisosDetalladoSemanal

        a = FactAvisosDetalladoSemanal.objects.get(servicio_aviso__codigo="mantenimiento_obras")
        assert (a.num_registrados, a.num_atendidos, a.num_pendientes) == (68, 36, 32)

    def test_CP17_limpieza_91_90_1(self, ficha_cargada):
        from apps.core.models_adenda import FactAvisosDetalladoSemanal

        a = FactAvisosDetalladoSemanal.objects.get(servicio_aviso__codigo="limpieza_desinfeccion")
        assert (a.num_registrados, a.num_atendidos, a.num_pendientes) == (91, 90, 1)

    def test_CP18_mantenimiento_tic_9_9_0(self, ficha_cargada):
        from apps.core.models_adenda import FactAvisosDetalladoSemanal

        a = FactAvisosDetalladoSemanal.objects.get(servicio_aviso__codigo="mantenimiento_tic")
        assert (a.num_registrados, a.num_atendidos, a.num_pendientes) == (9, 9, 0)

    def test_CP19_total_personal_319(self, ficha_cargada):
        from apps.core.models_adenda import FactPersonalSemanal

        total = sum(p.cantidad_trabajadores for p in FactPersonalSemanal.objects.all())
        assert total == 319

    def test_CP20_estatal_seguridad_108(self, ficha_cargada):
        from apps.core.models_adenda import Empresa, FactPersonalSemanal

        e = Empresa.objects.get(nombre="Estatal de Seguridad")
        total = sum(p.cantidad_trabajadores for p in FactPersonalSemanal.objects.filter(empresa=e))
        assert total == 108

    def test_CP21_total_m2_pma(self, ficha_cargada):
        from apps.core.models_adenda import FactAreaServicioSemanal

        total_m2 = sum(float(s.m2_intervenidos or 0) for s in FactAreaServicioSemanal.objects.all())
        assert abs(float(total_m2) - 28228.77) < 0.05

    def test_CP22_servicio_mayor_area_es_medicina_interna(self, ficha_cargada):
        from apps.core.models_adenda import FactAreaServicioSemanal

        mayor = FactAreaServicioSemanal.objects.filter(m2_intervenidos__isnull=False).order_by("-m2_intervenidos").first()
        assert mayor is not None
        assert mayor.codigo_pma == "U-2.4.2."
        assert abs(float(mayor.m2_intervenidos) - 4740.55) < 0.05


@pytest.mark.django_db
class TestEndpoints:
    def test_endpoint_avisos_detallado(self, client, ficha_cargada, django_user_model):
        # Auth: DRF exige sesión; usamos un usuario de prueba y forzamos login.
        u = django_user_model.objects.create_user(username="t", password="t")
        client.login(username="t", password="t")

        r = client.get("/api/avisos/detallado/")
        assert r.status_code == 200
        data = r.json()
        assert len(data["items"]) == 7
        mob = next(i for i in data["items"] if i["codigo"] == "mantenimiento_obras")
        assert mob["registrados"] == 68

    def test_endpoint_personal_total(self, client, ficha_cargada, django_user_model):
        django_user_model.objects.create_user(username="t2", password="t2")
        client.login(username="t2", password="t2")

        r = client.get("/api/personal/por-empresa/")
        assert r.status_code == 200
        assert r.json()["total_trabajadores"] == 319

    def test_endpoint_eficiencia(self, client, ficha_cargada, django_user_model):
        django_user_model.objects.create_user(username="t3", password="t3")
        client.login(username="t3", password="t3")

        r = client.get("/api/eficiencia/")
        assert r.status_code == 200
        kpis = r.json()["kpis"]
        assert abs(kpis["m2_total_pma"] - 28228.77) < 0.05
        assert abs(kpis["avisos_atendidos_por_trabajador"] - (135 / 319)) < 0.001

