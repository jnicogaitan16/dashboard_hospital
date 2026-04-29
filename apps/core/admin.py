from django.contrib import admin

from apps.core import models


@admin.register(models.DimArchivo)
class DimArchivoAdmin(admin.ModelAdmin):
    list_display = ("nombre_original", "sha256", "cargado_en")
    search_fields = ("nombre_original", "sha256")
    ordering = ("-cargado_en",)


@admin.register(models.DimHojaVersion)
class DimHojaVersionAdmin(admin.ModelAdmin):
    list_display = ("archivo", "nombre_hoja", "version", "es_vigente", "cargado_en")
    list_filter = ("nombre_hoja", "es_vigente")
    search_fields = ("archivo__nombre_original", "nombre_hoja", "hoja_sha256")
    ordering = ("-cargado_en",)


@admin.register(models.DimServicio)
class DimServicioAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "es_activo")
    list_filter = ("es_activo",)
    search_fields = ("codigo", "nombre")
    ordering = ("nombre",)


@admin.register(models.DimSubservicio)
class DimSubservicioAdmin(admin.ModelAdmin):
    list_display = ("servicio", "codigo", "nombre", "es_activo")
    list_filter = ("servicio", "es_activo")
    search_fields = ("codigo", "nombre", "servicio__nombre")
    ordering = ("servicio__nombre", "nombre")


@admin.register(models.DimTiempo)
class DimTiempoAdmin(admin.ModelAdmin):
    list_display = ("year", "semana_iso", "fecha_inicio", "fecha_fin")
    list_filter = ("year",)
    ordering = ("-fecha_inicio",)


@admin.register(models.DimOrigenAviso)
class DimOrigenAvisoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre")
    search_fields = ("codigo", "nombre")
    ordering = ("nombre",)


@admin.register(models.DimIndicador)
class DimIndicadorAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "unidad")
    search_fields = ("codigo", "nombre")
    ordering = ("nombre",)


@admin.register(models.DimGrafico)
class DimGraficoAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "indicador", "es_activo")
    list_filter = ("es_activo",)
    search_fields = ("codigo", "nombre")
    ordering = ("nombre",)


@admin.register(models.StgHojaCeldas)
class StgHojaCeldasAdmin(admin.ModelAdmin):
    list_display = ("hoja_version", "fila", "columna")
    list_filter = ("hoja_version__nombre_hoja",)
    ordering = ("hoja_version", "fila", "columna")


@admin.register(models.FactOcupacionSemanal)
class FactOcupacionSemanalAdmin(admin.ModelAdmin):
    list_display = ("tiempo", "servicio", "subservicio", "camas_disponibles", "camas_ocupadas", "ocupacion_pct", "hoja_version")
    list_filter = ("tiempo", "servicio")
    search_fields = ("servicio__nombre", "servicio__codigo", "hoja_version__nombre_hoja")


@admin.register(models.FactAvisosSemanal)
class FactAvisosSemanalAdmin(admin.ModelAdmin):
    list_display = ("tiempo", "servicio", "subservicio", "origen_aviso", "cantidad", "hoja_version")
    list_filter = ("tiempo", "servicio", "origen_aviso")
    search_fields = ("servicio__nombre", "origen_aviso__nombre", "hoja_version__nombre_hoja")


@admin.register(models.FactGraficoSemanal)
class FactGraficoSemanalAdmin(admin.ModelAdmin):
    list_display = ("tiempo", "grafico")
    list_filter = ("tiempo", "grafico")
    search_fields = ("grafico__codigo", "grafico__nombre")
    ordering = ("-tiempo__fecha_inicio", "grafico__nombre")
