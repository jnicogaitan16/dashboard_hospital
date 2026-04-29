# Generated manually: snapshot de gráficos por semana (no altera otras tablas).

import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0008_adenda_01_areas_servicio"),
    ]

    operations = [
        migrations.CreateModel(
            name="FactGraficoSemanal",
            fields=[
                ("id", models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False, serialize=False)),
                ("config", models.JSONField(blank=True, default=dict)),
                (
                    "grafico",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fact_grafico_semanal",
                        to="core.dimgrafico",
                    ),
                ),
                (
                    "tiempo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="fact_grafico_semanal",
                        to="core.dimtiempo",
                    ),
                ),
            ],
            options={
                "db_table": "fact_grafico_semanal",
            },
        ),
        migrations.AddConstraint(
            model_name="factgraficosemanal",
            constraint=models.UniqueConstraint(
                fields=("tiempo", "grafico"),
                name="uq_fact_grafico_semanal_tiempo_grafico",
            ),
        ),
        migrations.AddIndex(
            model_name="factgraficosemanal",
            index=models.Index(fields=["tiempo", "grafico"], name="fact_grafic_tiempo__6482f6_idx"),
        ),
        migrations.AddIndex(
            model_name="factgraficosemanal",
            index=models.Index(fields=["grafico", "tiempo"], name="fact_grafic_grafico_2970be_idx"),
        ),
    ]
