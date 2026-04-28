from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.shortcuts import render


@login_required
def ejecutivo(request):
    return render(request, "dashboard/ejecutivo.html")


@login_required
def detalle(request):
    return render(request, "dashboard/detalle.html")


@login_required
def graficos(request):
    return render(request, "dashboard/graficos.html")


@login_required
def prospeccion(request):
    return render(request, "dashboard/prospeccion.html")


@login_required
def vista5_avisos(request):
    return render(request, "dashboard/vista5_avisos.html")


@login_required
def vista6_eficiencia(request):
    return render(request, "dashboard/vista6_eficiencia.html")
