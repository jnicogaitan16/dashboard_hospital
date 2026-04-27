from django.contrib import admin

from apps.etl import models


@admin.register(models.UploadedWorkbook)
class UploadedWorkbookAdmin(admin.ModelAdmin):
    list_display = ("original_filename", "uploaded_at", "uploaded_by", "sha256")
    search_fields = ("original_filename", "sha256", "uploaded_by__username")
    ordering = ("-uploaded_at",)


@admin.register(models.ETLRun)
class ETLRunAdmin(admin.ModelAdmin):
    list_display = ("id", "status", "created_at", "created_by", "workbook")
    list_filter = ("status",)
    ordering = ("-created_at",)
