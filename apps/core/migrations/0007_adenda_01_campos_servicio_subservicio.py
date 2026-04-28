from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0006_adenda_01_modelos"),
    ]

    operations = [
        migrations.AddField(
            model_name="dimservicio",
            name="m2_intervenidos",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name="dimservicio",
            name="pct_habilitado_default",
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=6, null=True),
        ),
        migrations.AddField(
            model_name="dimsubservicio",
            name="unidad_medida",
            field=models.CharField(
                choices=[
                    ("CAMA", "Cama"),
                    ("SALA", "Sala"),
                    ("CONSULTORIO", "Consultorio"),
                    ("LABORATORIO", "Laboratorio"),
                    ("PUESTO", "Puesto"),
                    ("ANEXO", "Anexo"),
                    ("CENTRAL", "Central"),
                    ("NEVERA", "Nevera"),
                    ("UN", "Unidad genérica"),
                ],
                default="UN",
                max_length=20,
            ),
        ),
    ]

