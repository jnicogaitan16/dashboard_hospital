from django.urls import path

from apps.api import viewsets

dashboard_resumen = viewsets.DashboardViewSet.as_view({"get": "resumen"})
ocupacion_list = viewsets.OcupacionViewSet.as_view({"get": "list"})
ocupacion_detail = viewsets.OcupacionViewSet.as_view({"get": "retrieve"})
avisos_por_origen = viewsets.AvisosViewSet.as_view({"get": "por_origen"})
graficos_list = viewsets.GraficosViewSet.as_view({"get": "list"})
graficos_datos = viewsets.GraficosViewSet.as_view({"get": "datos"})
versiones_list = viewsets.VersionesViewSet.as_view({"get": "list"})
tiempos_list = viewsets.TiemposViewSet.as_view({"get": "list"})
simulacion_calcular = viewsets.SimulacionViewSet.as_view({"post": "calcular"})
cargar_ficha = viewsets.CargarFichaViewSet.as_view({"post": "create"})

urlpatterns = [
    path("dashboard/resumen/", dashboard_resumen),
    path("ocupacion/", ocupacion_list),
    path("ocupacion/<uuid:pk>/", ocupacion_detail),
    path("avisos/por-origen/", avisos_por_origen),
    path("graficos/", graficos_list),
    path("graficos/<str:codigo>/datos/", graficos_datos),
    path("versiones/", versiones_list),
    path("tiempos/", tiempos_list),
    path("simulacion/calcular/", simulacion_calcular),
    path("cargar-ficha/", cargar_ficha),
]
