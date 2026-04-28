from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0007_adenda_01_campos_servicio_subservicio"),
    ]

    operations = [
        migrations.CreateModel(
            name="FactAreaServicioSemanal",
            fields=[
                ("area_id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("codigo_pma", models.CharField(max_length=64)),
                ("nombre", models.CharField(max_length=255)),
                ("m2_intervenidos", models.DecimalField(decimal_places=2, max_digits=10)),
                ("pct_habilitado_default", models.DecimalField(blank=True, decimal_places=4, max_digits=6, null=True)),
                ("pct_ocupacion_default", models.DecimalField(blank=True, decimal_places=4, max_digits=6, null=True)),
                ("hoja_version", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.dimhojaversion")),
                ("tiempo", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.dimtiempo")),
            ],
            options={
                "db_table": "fact_area_servicio_semanal",
            },
        ),
        migrations.AddConstraint(
            model_name="factareaserviciosemanal",
            constraint=models.UniqueConstraint(
                fields=("hoja_version", "tiempo", "codigo_pma", "nombre"),
                name="uq_fact_area_servicio_sem",
            ),
        ),
        migrations.AddIndex(
            model_name="factareaserviciosemanal",
            index=models.Index(fields=["tiempo", "codigo_pma"], name="fact_area_tiempo_codigo_idx"),
        ),
    ]

