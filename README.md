# site-django-kit

Öffentlicher Webseiten- und Redaktionsbereich für Django + `django-design-studio` mit visueller Click-to-Edit-Seitenbearbeitung, redaktionssicheren Inhaltsblöcken, Jahresprogramm (Web + PDF-Broschüre) und Künstler-/Personen-Detailseiten.

## Kernfunktionen

- **Redaktions-Cockpit & Seitenverwaltung**:
  - Zentrale Übersicht aller Seiten, Menüs, News, Termine, `SiteConfig` (SEO, Impressum, Datenschutz, Footer, Social Links) sowie `sitemap.xml`, `robots.txt` und RSS-Feed.
  - Öffentliche Webseite verwendet automatisch Top-Menü-Navigation und das konfigurierte Web-Studio-Theme.
- **Visueller 3-Zonen Click-to-Edit Seiten-Editor (`page_editor.html`)**:
  - Basiert auf `DSClickToEdit`: direktes Inline-Bearbeiten von Überschriften, Fließtexten, Rich-Text (inkl. Inline-Farben, Bild-Upload & CTA-Button-Erhalt) und Bild-Slots direkt auf der Live-Seite.
  - Permanent sichtbare Block-Aktionsleiste (`.ds-cte-block-bar`) für Reihenfolge, Einstellungen, Duplizieren und Löschen.
  - Desktop-, Tablet- und Mobile-Vorschau (mit echtem Mobile-Stacking), Vorschau-/Bearbeiten-Umschalter, Live-Ansicht (`bi-globe2`) und Meta-Inspektor.
- **Redaktionssichere Inhaltsblöcke (`PageBlock`)**:
  - `hero`, `text_image`, `news_feed`, `upcoming_events`, `people_grid` (Fotos, Breite, Karten-Optik, Kompakt), `downloads`, `faq_list`, `public_form`, `stats_bar`, `video` (MP4-Upload + 2-Klick-YouTube/Vimeo), `photo_gallery` (Grid/Karussell + Lightbox + Termin-/Personen-Link).
  - **`artwork_gallery` (Werk-Galerie)**: Präsentiert öffentliche Werke aus `list-django-kit` („Meine Werke“) mit Künstler-Auswahl/Filter-Pills, Spaltenzahl, Detail-Vorschaubildern (`+N`) und Vollbild-Leuchtkasten (`DSLightbox`).
- **Jahresprogramm & Broschüren-PDF**:
  - Prosa-Jahresprogramm unter `/programm/` sowie druckfertiger PDF-Export unter `/programm/pdf/` (`xhtml2pdf`).
- **Personen-Detailseiten & News-Archiv**:
  - `/personen/<id>/` zeigt Vita, Foto, verknüpfte Angebote und automatisch zugeordnete öffentliche Werke (Lookup über `Person.user_id` mit `email`-Fallback) inkl. Leuchtkasten.
  - `/news/archiv/` für abgelaufene oder archivierte Meldungen.

## Wichtige URLs

- `/` – Öffentliche Startseite & Inhaltsseiten (`/<slug>/`)
- `/programm/` & `/programm/pdf/` – Jahresprogramm & PDF-Broschüre
- `/personen/<id>/` – Öffentliche Personen-/Künstler-Detailseite
- `/news/archiv/` – News-Archiv
- `/site/cockpit/` & `/site/manage/` – Redaktions-Cockpit & Seitenverwaltung
- `/site/pages/<id>/edit/` – Visueller Click-to-Edit Seiten-Editor

## Einbindung

```python
# settings.py
INSTALLED_APPS = [..., "design_studio", "site_kit"]

# urls.py
from ops_kit.runtime import optional_kit_path
urlpatterns += optional_kit_path("site_kit", "", "site_kit.urls")
```

## Tests

```bash
python tests/test_site_kit.py
```
