from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0005_dimtiempo_metadata"),
    ]

    operations = [
        migrations.CreateModel(
            name="ServicioAviso",
            fields=[
                ("servicio_aviso_id", models.AutoField(primary_key=True, serialize=False)),
                ("codigo", models.CharField(max_length=50, unique=True)),
                ("nombre", models.CharField(max_length=200)),
                ("descripcion", models.TextField(blank=True)),
                ("orden_visual", models.PositiveSmallIntegerField(default=0)),
            ],
            options={
                "db_table": "dim_servicio_aviso",
                "ordering": ["orden_visual"],
            },
        ),
        migrations.CreateModel(
            name="Empresa",
            fields=[
                ("empresa_id", models.AutoField(primary_key=True, serialize=False)),
                ("nombre", models.CharField(max_length=200, unique=True)),
                (
                    "tipo",
                    models.CharField(
                        choices=[
                            ("OPERADORA", "Operadora"),
                            ("SUBCONTRATISTA", "Subcontratista"),
                            ("OPERATIVO", "Operativo (sin empresa madre)"),
                            ("INTERVENTORIA", "Interventoría"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "es_virtual",
                    models.BooleanField(
                        default=False,
                        help_text="True para Subcontratistas Operativos (no aparece como empresa madre en el Excel)",
                    ),
                ),
            ],
            options={
                "db_table": "dim_empresa",
                "ordering": ["nombre"],
            },
        ),
        migrations.CreateModel(
            name="FactAvisosDetalladoSemanal",
            fields=[
                ("aviso_det_id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("num_registrados", models.PositiveIntegerField(default=0)),
                ("num_atendidos", models.PositiveIntegerField(default=0)),
                ("num_pendientes", models.PositiveIntegerField(default=0)),
                ("pct_cierre", models.DecimalField(blank=True, decimal_places=4, max_digits=6, null=True)),
                (
                    "hoja_version",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.dimhojaversion"),
                ),
                ("tiempo", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.dimtiempo")),
                (
                    "servicio_aviso",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.servicioaviso"),
                ),
            ],
            options={
                "db_table": "fact_avisos_detallado_semanal",
            },
        ),
        migrations.CreateModel(
            name="FactPersonalSemanal",
            fields=[
                ("personal_id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("rol_servicio", models.CharField(max_length=200)),
                ("cantidad_trabajadores", models.PositiveIntegerField()),
                (
                    "hoja_version",
                    models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.dimhojaversion"),
                ),
                ("tiempo", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.dimtiempo")),
                ("empresa", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="core.empresa")),
            ],
            options={
                "db_table": "fact_personal_semanal",
            },
        ),
        migrations.AddConstraint(
            model_name="factavisosdetalladosemanal",
            constraint=models.UniqueConstraint(
                fields=("hoja_version", "tiempo", "servicio_aviso"),
                name="uq_fact_avisos_det_sem",
            ),
        ),
        migrations.AddIndex(
            model_name="factavisosdetalladosemanal",
            index=models.Index(fields=["tiempo", "servicio_aviso"], name="fact_avisos_det_tiempo_servicio_aviso_idx"),
        ),
        migrations.AddIndex(
            model_name="factpersonalsemanal",
            index=models.Index(fields=["tiempo", "empresa"], name="fact_personal_tiempo_empresa_idx"),
        ),
    ]

