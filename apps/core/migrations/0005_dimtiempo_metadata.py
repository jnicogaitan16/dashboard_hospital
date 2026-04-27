from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0004_graficos"),
    ]

    operations = [
        migrations.AddField(
            model_name="dimtiempo",
            name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
