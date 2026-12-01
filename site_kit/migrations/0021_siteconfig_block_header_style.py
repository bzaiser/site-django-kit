from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("site_kit", "0020_alter_pageblock_block_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="siteconfig",
            name="block_header_style",
            field=models.CharField(
                choices=[
                    ("clean", "Schlicht im Inhalt (Standard)"),
                    ("divider", "Dezent mit Trennlinie"),
                    ("bar", "Abgesetzte Kopfzeile"),
                ],
                default="clean",
                max_length=16,
            ),
        ),
    ]
