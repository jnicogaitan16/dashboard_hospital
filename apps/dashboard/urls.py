from django.urls import path

from apps.dashboard import views

app_name = "dashboard"

urlpatterns = [
    path("", views.ejecutivo, name="ejecutivo"),
    path("detalle/", views.detalle, name="detalle"),
    path("graficos/", views.graficos, name="graficos"),
    path("prospeccion/", views.prospeccion, name="prospeccion"),
    path("vista5/avisos/", views.vista5_avisos, name="vista5_avisos"),
    path("vista6/eficiencia/", views.vista6_eficiencia, name="vista6_eficiencia"),
]
