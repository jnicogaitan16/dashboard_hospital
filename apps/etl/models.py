from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class UploadedWorkbook(models.Model):
    """
    Representa un archivo Excel subido como ficha semanal.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="uploaded_workbooks",
    )

    original_filename = models.CharField(max_length=255)
    file = models.FileField(upload_to="uploads/workbooks/%Y/%m/%d/")
    sha256 = models.CharField(max_length=64, db_index=True)

    class Meta:
        indexes = [
            models.Index(fields=["uploaded_at"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.original_filename} ({self.uploaded_at:%Y-%m-%d %H:%M})"


class ETLRun(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "PENDING"
        RUNNING = "RUNNING", "RUNNING"
        SUCCESS = "SUCCESS", "SUCCESS"
        FAILED = "FAILED", "FAILED"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="etl_runs",
    )

    workbook = models.ForeignKey(
        UploadedWorkbook,
        on_delete=models.PROTECT,
        related_name="etl_runs",
    )

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    stats = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=["created_at"]),
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:  # pragma: no cover
        return f"ETLRun {self.id} ({self.status})"
