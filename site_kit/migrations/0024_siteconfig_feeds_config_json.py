from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("site_kit", "0023_newsletter"),
    ]

    operations = [
        migrations.AddField(
            model_name="siteconfig",
            name="feeds_config_json",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
