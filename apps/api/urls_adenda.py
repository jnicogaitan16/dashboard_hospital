from django.urls import path

from apps.api import viewsets_adenda as v

avisos_detallado = v.AvisosDetalladoViewSet.as_view({"get": "list"})
avisos_detallado_resumen = v.AvisosDetalladoResumenViewSet.as_view({"get": "list"})
personal_por_empresa = v.PersonalPorEmpresaViewSet.as_view({"get": "list"})
eficiencia = v.EficienciaViewSet.as_view({"get": "list"})

urlpatterns = [
    path("avisos/detallado/", avisos_detallado),
    path("avisos/detallado/resumen/", avisos_detallado_resumen),
    path("personal/por-empresa/", personal_por_empresa),
    path("eficiencia/", eficiencia),
]

