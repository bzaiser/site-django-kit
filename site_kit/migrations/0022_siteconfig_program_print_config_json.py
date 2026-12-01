from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("site_kit", "0021_siteconfig_block_header_style"),
    ]

    operations = [
        migrations.AddField(
            model_name="siteconfig",
            name="program_print_config_json",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
