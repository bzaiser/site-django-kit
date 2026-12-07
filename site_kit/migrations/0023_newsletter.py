import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("site_kit", "0022_siteconfig_program_print_config_json"),
    ]

    operations = [
        migrations.AlterField(
            model_name="pageblock",
            name="block_type",
            field=models.CharField(
                choices=[
                    ("hero", "Hero-Kopfbereich"),
                    ("text_image", "Text & Bild"),
                    ("news_feed", "News-Feed (list_kit)"),
                    ("collection_list", "Liste / Sammlung (list_kit)"),
                    ("upcoming_events", "Nächste Termine (cal_kit)"),
                    ("people_grid", "Vorstand / Kontakte (domain_kit)"),
                    ("downloads", "Downloads (domain_kit)"),
                    ("faq_list", "FAQ-Akkordeon (list_kit)"),
                    ("public_form", "Öffentliches Formular (list_kit)"),
                    ("newsletter_signup", "Newsletter-Anmeldung (Opt-In)"),
                    ("quick_links", "Schnellzugriffe / Link-Kacheln"),
                    ("program_hub", "Programme-Übersicht / Hub (cal_kit)"),
                    ("annual_program", "Jahresprogramm / Angebotskatalog (cal_kit)"),
                    ("photo_gallery", "Bildergalerie / Impressionen (list_kit)"),
                    ("artwork_gallery", "Mitglieder-Werke / Künstler-Galerie (list_kit)"),
                    ("video", "Video (Upload / YouTube / Vimeo)"),
                    ("stats_bar", "Kennzahlen-Leiste"),
                    ("rich_html", "HTML / WYSIWYG (Admin-Layout)"),
                ],
                default="text_image",
                max_length=32,
            ),
        ),
        migrations.CreateModel(
            name="NewsletterSubscriber",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.EmailField(max_length=180, unique=True)),
                ("name", models.CharField(blank=True, default="", max_length=140)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Wartet auf Bestätigung (Opt-In)"),
                            ("active", "Aktiv"),
                            ("unsubscribed", "Abgemeldet (Opt-Out)"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=20,
                    ),
                ),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("web_optin", "Webseite (Double-Opt-In)"),
                            ("member_import", "Mitgliederliste"),
                            ("manual", "Manuell"),
                        ],
                        default="web_optin",
                        max_length=20,
                    ),
                ),
                ("person_ref", models.CharField(blank=True, db_index=True, default="", max_length=64)),
                ("confirm_token", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("unsubscribe_token", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("confirmed_at", models.DateTimeField(blank=True, null=True)),
                ("unsubscribed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "ordering": ["-created_at", "email"],
            },
        ),
        migrations.CreateModel(
            name="NewsletterIssue",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("subject", models.CharField(max_length=200)),
                ("slug", models.SlugField(blank=True, max_length=220, unique=True)),
                ("preheader", models.CharField(blank=True, default="", max_length=220)),
                ("sender_name", models.CharField(blank=True, default="", max_length=140)),
                ("greeting", models.CharField(blank=True, default="Liebe Vereinsmitglieder und Freunde,", max_length=200)),
                ("intro_html", models.TextField(blank=True, default="")),
                ("show_toc", models.BooleanField(default=True)),
                ("selected_news_ids_json", models.JSONField(blank=True, default=list)),
                ("selected_event_ids_json", models.JSONField(blank=True, default=list)),
                ("event_notes_json", models.JSONField(blank=True, default=dict)),
                ("sections_json", models.JSONField(blank=True, default=list)),
                ("selected_doc_ids_json", models.JSONField(blank=True, default=list)),
                ("quote_text", models.TextField(blank=True, default="")),
                ("closing_text", models.CharField(blank=True, default="Herzliche Grüße", max_length=180)),
                (
                    "status",
                    models.CharField(
                        choices=[("draft", "Entwurf"), ("sent", "Versendet")],
                        db_index=True,
                        default="draft",
                        max_length=16,
                    ),
                ),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("sent_count", models.PositiveIntegerField(default=0)),
                ("failed_count", models.PositiveIntegerField(default=0)),
                ("rendered_snapshot_html", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "ordering": ["-sent_at", "-created_at", "-id"],
            },
        ),
    ]
