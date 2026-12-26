import uuid

from django.db import models
from django.utils.text import slugify


class SiteConfig(models.Model):
    CONTAINER_WIDTH_CHOICES = [
        ("narrow", "Schmal (max. 960 px)"),
        ("standard", "Mittel (max. 1140 px)"),
        ("wide", "Breit (max. 1380 px)"),
        ("full", "Fensterbreite (100 %)"),
    ]
    PAGE_MARGIN_CHOICES = [
        ("minimal", "Minimal (Smartphone-nah)"),
        ("compact", "Schmal"),
        ("normal", "Mittel"),
        ("wide", "Großzügig"),
    ]
    HOME_NAV_MODE_CHOICES = [
        ("icon_text", "Icon + Text"),
        ("icon", "Nur Home-Icon"),
        ("off", "Ausblenden"),
    ]
    PROGRAM_HUB_LAYOUT_CHOICES = [
        ("cards_large", "Große Karten (Standard)"),
        ("cards_small", "Kleine Kacheln (3-spaltig)"),
        ("compact", "Kompaktliste"),
        ("carousel", "Karussell / Slider"),
    ]
    BLOCK_HEADER_STYLE_CHOICES = [
        ("clean", "Schlicht im Inhalt (Standard)"),
        ("divider", "Dezent mit Trennlinie"),
        ("bar", "Abgesetzte Kopfzeile"),
    ]
    SHOP_MODE_CHOICES = [
        ("page", "Eigene Shop-Seite (/shop/)"),
        ("home", "Startseite als Shop (kein extra Menüpunkt)"),
    ]

    site_name = models.CharField(max_length=140, default="Mein Verein")
    tagline = models.CharField(max_length=220, blank=True, default="")
    logo = models.FileField(upload_to="site_kit/logo/", blank=True, null=True)
    logo_url = models.URLField(blank=True, default="")
    container_width = models.CharField(max_length=16, choices=CONTAINER_WIDTH_CHOICES, default="standard")
    page_margin = models.CharField(max_length=16, choices=PAGE_MARGIN_CHOICES, default="normal")
    home_nav_mode = models.CharField(max_length=16, choices=HOME_NAV_MODE_CHOICES, default="icon_text")
    home_nav_label = models.CharField(max_length=40, default="Start")
    nav_config_json = models.JSONField(default=dict, blank=True)
    footer_text = models.CharField(max_length=220, blank=True, default="")
    footer_config_json = models.JSONField(default=dict, blank=True)
    imprint_text = models.TextField(blank=True, default="")
    privacy_text = models.TextField(blank=True, default="")
    contact_email = models.EmailField(blank=True, default="")
    default_genre = models.CharField(max_length=40, blank=True, default="")
    member_login_url = models.CharField(max_length=160, default="/accounts/login/")
    member_app_url = models.CharField(max_length=160, default="/app/")
    events_layout = models.CharField(max_length=16, default="row")
    events_image_position = models.CharField(max_length=16, default="left")
    events_show_description = models.BooleanField(default=False)
    events_group_by_category = models.BooleanField(default=True)
    program_card_mode = models.CharField(max_length=24, default="equal_max")
    program_hub_layout = models.CharField(max_length=24, choices=PROGRAM_HUB_LAYOUT_CHOICES, default="cards_large")
    block_header_style = models.CharField(max_length=16, choices=BLOCK_HEADER_STYLE_CHOICES, default="clean")
    program_print_config_json = models.JSONField(default=dict, blank=True)
    feeds_config_json = models.JSONField(default=dict, blank=True)
    website_theme_locked = models.BooleanField(default=False)
    website_theme_json = models.JSONField(default=dict, blank=True)
    enable_demo_design_switcher = models.BooleanField(default=False)
    shop_mode = models.CharField(max_length=16, choices=SHOP_MODE_CHOICES, default="page")
    shop_home_anchor = models.CharField(
        max_length=80,
        blank=True,
        default="",
        help_text="Optionaler Anker auf der Startseite für den Shop-Absprung (z. B. moodsticks).",
    )

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return self.site_name

    @property
    def resolved_logo_url(self) -> str:
        if self.logo:
            try:
                return self.logo.url
            except Exception:
                pass
        return (self.logo_url or "").strip()

    @property
    def container_class(self) -> str:
        cw = self.container_width or "standard"
        pm = self.page_margin or "normal"
        if cw == "full":
            base = "container-fluid"
        elif cw == "wide":
            base = "container-xxl"
        else:
            base = "container"
        return f"{base} site-container site-w-{cw} site-m-{pm}"


class PublicPage(models.Model):
    title = models.CharField(max_length=160)
    slug = models.SlugField(unique=True, max_length=180)
    is_home = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)
    meta_description = models.CharField(max_length=255, blank=True, default="")
    genre = models.CharField(max_length=40, blank=True, default="")
    menu_order = models.PositiveIntegerField(default=10)
    show_in_nav = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["menu_order", "title"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title)[:160] or "seite"
            cand = base
            idx = 2
            while PublicPage.objects.filter(slug=cand).exclude(pk=self.pk).exists():
                cand = f"{base[:150]}-{idx}"
                idx += 1
            self.slug = cand
        if self.is_home:
            PublicPage.objects.filter(is_home=True).exclude(pk=self.pk).update(is_home=False)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class PageBlock(models.Model):
    BLOCK_TYPE_CHOICES = [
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
        ("shop_catalog", "Shop / Produktkatalog (commerce_kit)"),
        ("mood_finder", "Stimmungs-Finder (Moodsticks)"),
        ("community_feed", "Community-Feed (community_kit)"),
        ("rich_html", "HTML / WYSIWYG (Admin-Layout)"),
    ]
    COL_SPAN_CHOICES = [
        (12, "Volle Breite (12/12)"),
        (9, "Drei Viertel (9/12)"),
        (8, "Zwei Drittel (8/12)"),
        (6, "Halbe Breite (6/12)"),
        (4, "Drittel Breite (4/12)"),
        (3, "Viertel Breite (3/12)"),
    ]

    page = models.ForeignKey(PublicPage, on_delete=models.CASCADE, related_name="blocks")
    block_type = models.CharField(max_length=32, choices=BLOCK_TYPE_CHOICES, default="text_image")
    col_span = models.PositiveSmallIntegerField(choices=COL_SPAN_CHOICES, default=12)
    title = models.CharField(max_length=180, blank=True, default="")
    subtitle = models.CharField(max_length=255, blank=True, default="")
    body = models.TextField(blank=True, default="")
    image = models.FileField(upload_to="site_kit/blocks/%Y/%m/", blank=True, null=True)
    image_url = models.URLField(blank=True, default="")
    media_asset = models.ForeignKey(
        "design_studio.MediaAsset",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    bg_image = models.FileField(upload_to="site_kit/block_bg/%Y/%m/", blank=True, null=True)
    bg_media_asset = models.ForeignKey(
        "design_studio.MediaAsset",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    video_file = models.FileField(upload_to="site_kit/videos/%Y/%m/", blank=True, null=True)
    cta_label = models.CharField(max_length=80, blank=True, default="")
    cta_url = models.CharField(max_length=255, blank=True, default="")
    config_json = models.JSONField(default=dict, blank=True)
    position = models.PositiveIntegerField(default=0)
    is_visible = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.page.title} · {self.get_block_type_display()}"

    @property
    def resolved_image_url(self) -> str:
        if self.media_asset_id:
            try:
                if self.media_asset and self.media_asset.url:
                    return self.media_asset.url
            except Exception:
                pass
        if self.image:
            try:
                return self.image.url
            except Exception:
                pass
        return (self.image_url or "").strip()

    @property
    def resolved_video_url(self) -> str:
        if self.video_file:
            try:
                return self.video_file.url
            except Exception:
                pass
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        return (cfg.get("video_url") or "").strip()

    @property
    def grid_col_class(self) -> str:
        return {
            9: "col-12 col-lg-9",
            8: "col-12 col-lg-8",
            6: "col-12 col-lg-6",
            4: "col-12 col-md-6 col-lg-4",
            3: "col-12 col-md-6 col-lg-3",
        }.get(self.col_span, "col-12")

    @property
    def resolved_bg_image_url(self) -> str:
        if self.bg_media_asset_id:
            try:
                if self.bg_media_asset and self.bg_media_asset.url:
                    return self.bg_media_asset.url
            except Exception:
                pass
        if self.bg_image:
            try:
                return self.bg_image.url
            except Exception:
                pass
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        return (cfg.get("bg_image_url") or "").strip()

    @property
    def bg_color(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("bg_color") or "").strip()
        if val.startswith("#") and len(val) in (4, 7):
            return val
        return ""

    @property
    def anchor(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        return slugify((cfg.get("anchor") or "").strip())[:60]

    @property
    def resolved_anchor(self) -> str:
        if self.anchor:
            return self.anchor
        title_slug = slugify((self.title or "").strip())[:60]
        if title_slug:
            return title_slug
        return f"block-{self.pk}" if self.pk else ""

    @property
    def bg_overlay(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("bg_overlay") or "dark").strip()
        return val if val in ("dark", "light", "none") else "dark"

    @property
    def is_dark_surface(self) -> bool:
        sv = self.style_variant
        if self.resolved_bg_image_url:
            if sv == "primary" and self.bg_overlay != "light":
                return True
            return self.bg_overlay == "dark"
        return sv == "primary"

    @property
    def style_variant(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("style_variant") or "card").strip()
        return val if val in ("card", "solid", "flat", "flat_solid", "subtle", "primary", "bg_image") else "card"

    @property
    def block_padding(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("block_padding") or "").strip()
        if not val and self.block_type == "video":
            vp = (cfg.get("video_padding") or "normal").strip()
            val = {"none": "none", "narrow": "compact"}.get(vp, "normal")
        return val if val in ("none", "compact", "normal", "spacious") else "normal"

    @property
    def text_align(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("text_align") or "auto").strip()
        return val if val in ("auto", "left", "center", "right") else "auto"

    @property
    def text_align_class(self) -> str:
        return {
            "left": "text-start",
            "center": "text-center",
            "right": "text-end",
        }.get(self.text_align, "")

    @property
    def block_padding_class(self) -> str:
        if self.style_variant == "flat":
            return ""
        bp = self.block_padding
        if bp == "none":
            return "card-body p-0"
        if bp == "compact" or self.is_compact:
            return "card-body p-2 p-sm-3"
        if bp == "spacious":
            return "card-body p-4 p-md-5"
        return "card-body p-3 p-md-4"

    @property
    def card_wrapper_class(self) -> str:
        sv = self.style_variant
        sv_cls = f"site-sv-{sv}"
        has_bg = bool(self.resolved_bg_image_url)
        if has_bg and self.is_dark_surface:
            txt = " text-white"
        elif has_bg and self.bg_overlay == "light":
            txt = " text-dark"
        else:
            txt = ""
        if sv == "flat":
            return f"{sv_cls} py-2{' rounded-4 overflow-hidden px-3' if has_bg else ''}{txt} h-100"
        if sv == "flat_solid":
            return f"{sv_cls} rounded-4 overflow-hidden{txt} h-100"
        if sv == "subtle":
            return f"{sv_cls} rounded-4 overflow-hidden border{txt} h-100"
        if sv == "primary":
            p_txt = " text-white" if (not has_bg or self.is_dark_surface) else (" text-dark" if self.bg_overlay == "light" else "")
            return f"{sv_cls} rounded-4 overflow-hidden shadow-sm{p_txt} h-100"
        if sv == "bg_image":
            b_txt = " text-white" if self.bg_overlay == "dark" else (" text-dark" if self.bg_overlay == "light" else "")
            return f"{sv_cls} rounded-4 overflow-hidden shadow-sm{b_txt} h-100"
        return f"{sv_cls} card shadow-sm rounded-4 overflow-hidden{txt} h-100"

    @property
    def card_wrapper_style(self) -> str:
        sv = self.style_variant
        img = self.resolved_bg_image_url
        if img:
            safe_img = img.replace("'", "").replace('"', "")
            if sv == "primary" and self.bg_overlay != "light":
                ov = "linear-gradient(color-mix(in srgb, var(--app-primary, #0d6efd) 68%, transparent), color-mix(in srgb, var(--app-primary, #0d6efd) 68%, transparent)), "
            elif self.bg_overlay == "dark":
                ov = "linear-gradient(rgba(15, 23, 42, 0.56), rgba(15, 23, 42, 0.56)), "
            elif self.bg_overlay == "light":
                ov = "linear-gradient(rgba(255, 255, 255, 0.76), rgba(255, 255, 255, 0.76)), "
            else:
                ov = ""
            cfg = self.config_json if isinstance(self.config_json, dict) else {}
            bg_pos = (cfg.get("bg_position") or "center").strip()
            if bg_pos not in ("center", "right bottom", "right top", "right center", "left bottom", "left top"):
                bg_pos = "center"
            bg_sz = (cfg.get("bg_size") or "cover").strip()
            if bg_sz not in ("cover", "contain", "auto 65%", "auto 40%"):
                bg_sz = "cover"
            col_css = f" background-color: {self.bg_color} !important;" if self.bg_color else ""
            extra = " box-shadow: none !important;" if sv == "flat_solid" else (" border: none !important;" if sv == "primary" else "")
            return (
                f"background-image: {ov}url('{safe_img}') !important;"
                f" background-position: {bg_pos} !important;"
                f" background-size: {bg_sz} !important;"
                f" background-repeat: no-repeat !important;{col_css}{extra}"
            )
        if sv == "solid":
            bg = self.bg_color or "var(--bs-body-bg, #ffffff)"
            return f"background: {bg} !important; backdrop-filter: none !important; -webkit-backdrop-filter: none !important;"
        if sv == "flat_solid":
            bg = self.bg_color or "var(--bs-body-bg, #ffffff)"
            return f"background: {bg} !important; box-shadow: none !important; backdrop-filter: none !important; -webkit-backdrop-filter: none !important;"
        if sv == "subtle":
            bg = self.bg_color or "color-mix(in srgb, var(--app-primary, #0d6efd) 10%, var(--bs-body-bg, #ffffff))"
            return f"background: {bg} !important; backdrop-filter: none !important; -webkit-backdrop-filter: none !important;"
        if sv == "primary":
            if self.bg_color:
                return f"background: {self.bg_color} !important; border: none !important;"
            return "background: var(--app-gradient, var(--app-primary, #0d6efd)) !important; border: none !important;"
        if sv == "bg_image":
            return "background: var(--app-gradient, var(--app-primary, #0d6efd)) !important;"
        if sv == "card" and self.bg_color:
            return f"background: {self.bg_color} !important;"
        return ""

    @property
    def image_position(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("image_position") or "middle-right").strip()
        valid = (
            "right", "left", "top", "bottom",
            "top-left", "top-center", "top-right",
            "middle-left", "middle-center", "middle-right",
            "bottom-left", "bottom-center", "bottom-right",
        )
        return val if val in valid else "middle-right"

    @property
    def image_shape(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("image_shape") or "rounded").strip()
        return val if val in ("rounded", "square", "circle") else "rounded"

    @property
    def image_aspect(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("image_aspect") or "auto").strip()
        return val if val in ("auto", "landscape", "portrait", "square") else "auto"

    @property
    def image_flat(self) -> bool:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        return bool(cfg.get("image_flat"))

    @property
    def hero_art_direction(self) -> bool:
        """Use automatic mobile portrait swap only for full-width cropped hero photos."""
        return self.image_size == "full" and not self.image_flat and self.image_aspect != "auto"

    @property
    def image_shape_class(self) -> str:
        shape = {
            "square": "rounded-0",
            "circle": "rounded-circle",
        }.get(self.image_shape, "rounded-4")
        return shape if self.image_flat else f"{shape} shadow-sm"

    @property
    def image_aspect_style(self) -> str:
        return {
            "landscape": "aspect-ratio: 16 / 9; object-fit: cover; width: 100%;",
            "portrait": "aspect-ratio: 3 / 4; object-fit: cover; width: 100%;",
            "square": "aspect-ratio: 1 / 1; object-fit: cover; width: 100%;",
        }.get(self.image_aspect, "")

    @property
    def image_size(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("image_size") or "md").strip()
        val = {"s": "sm", "m": "md", "l": "lg"}.get(val, val)
        return val if val in ("xs", "sm", "md", "lg", "xl", "full") else "md"

    @property
    def image_size_style(self) -> str:
        return {
            "xs": "max-width:72px;",
            "sm": "max-width:140px;",
            "md": "max-width:220px;",
            "lg": "max-width:340px;",
            "xl": "max-width:460px;",
            "full": "width:100%;",
        }.get(self.image_size, "max-width:220px;")

    @property
    def image_block_style(self) -> str:
        return f"{self.image_size_style}{self.image_aspect_style}"

    @property
    def cta_layout(self) -> str:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        val = (cfg.get("cta_layout") or "row").strip()
        return val if val in ("row", "stack", "row_stack_mobile") else "row"

    @property
    def cta_container_class(self) -> str:
        layout = self.cta_layout
        align = self.text_align
        if align == "auto":
            ip = self.image_position
            if ip == "middle-center":
                align = "center"
        if layout == "stack":
            ai = {
                "center": "align-items-center",
                "right": "align-items-end",
            }.get(align, "align-items-start")
            return f"d-flex flex-column gap-2 {ai}"
        if layout == "row_stack_mobile":
            jc = {
                "center": "justify-content-sm-center",
                "right": "justify-content-sm-end",
            }.get(align, "justify-content-sm-start")
            return f"d-flex flex-column flex-sm-row flex-wrap gap-2 align-items-stretch align-items-sm-center {jc}"
        jc = {
            "center": "justify-content-center",
            "right": "justify-content-end",
        }.get(align, "justify-content-start")
        return f"d-flex flex-wrap gap-2 align-items-center {jc}"

    def _resolve_cta_btn_class(self, style: str) -> str:
        dark = self.is_dark_surface
        is_compact = self.block_type == "text_image"
        if style == "solid":
            base = "btn-light" if dark else "btn-primary"
        elif style == "soft":
            base = (
                "bg-white bg-opacity-10 text-white border border-light border-opacity-25"
                if dark
                else "btn-outline-secondary"
            )
        else:  # outline
            base = "btn-outline-light" if dark else "btn-outline-primary"
        if is_compact:
            return f"{base} btn-sm"
        return base

    @property
    def cta_buttons(self) -> list[dict]:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        buttons: list[dict] = []
        primary_style = "outline" if self.block_type == "text_image" else "solid"
        lbl1 = (self.cta_label or "").strip()
        url1 = (self.cta_url or "").strip()
        if lbl1 and url1:
            buttons.append({
                "index": 1,
                "label": lbl1,
                "url": url1,
                "style": primary_style,
                "btn_class": self._resolve_cta_btn_class(primary_style),
            })
        for idx, default_style in ((2, "outline"), (3, "soft")):
            lbl = (cfg.get(f"cta_{idx}_label") or "").strip()
            url = (cfg.get(f"cta_{idx}_url") or "").strip()
            style = (cfg.get(f"cta_{idx}_style") or default_style).strip()
            if style not in ("solid", "outline", "soft"):
                style = default_style
            if lbl and url:
                buttons.append({
                    "index": idx,
                    "label": lbl,
                    "url": url,
                    "style": style,
                    "btn_class": self._resolve_cta_btn_class(style),
                })
        return buttons

    @property
    def cta_secondary_buttons(self) -> list[dict]:
        return [b for b in self.cta_buttons if b["index"] > 1]

    @property
    def role_filters(self) -> list[str]:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        vals = cfg.get("role_filters")
        if isinstance(vals, list):
            return [str(v).strip() for v in vals if str(v).strip()]
        single = (cfg.get("role_filter") or "").strip()
        return [single] if single else []

    @property
    def category_filters(self) -> list[str]:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        vals = cfg.get("category_filters")
        if isinstance(vals, list):
            return [str(v).strip() for v in vals if str(v).strip()]
        single = (cfg.get("category_filter") or "").strip()
        return [single] if single else []

    @property
    def role_filter(self) -> str:
        return ", ".join(self.role_filters)

    @property
    def category_filter(self) -> str:
        return ", ".join(self.category_filters)

    @property
    def is_compact(self) -> bool:
        cfg = self.config_json if isinstance(self.config_json, dict) else {}
        return bool(cfg.get("compact"))


class NewsletterSubscriber(models.Model):
    STATUS_CHOICES = [
        ("pending", "Wartet auf Bestätigung (Opt-In)"),
        ("active", "Aktiv"),
        ("unsubscribed", "Abgemeldet (Opt-Out)"),
    ]
    SOURCE_CHOICES = [
        ("web_optin", "Webseite (Double-Opt-In)"),
        ("member_import", "Mitgliederliste"),
        ("manual", "Manuell"),
    ]
    email = models.EmailField(unique=True, max_length=180)
    name = models.CharField(max_length=140, blank=True, default="")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending", db_index=True)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default="web_optin")
    person_ref = models.CharField(max_length=64, blank=True, default="", db_index=True)
    confirm_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    unsubscribe_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    unsubscribed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "email"]

    def __str__(self):
        return f"{self.email} ({self.status})"


class NewsletterIssue(models.Model):
    STATUS_CHOICES = [
        ("draft", "Entwurf"),
        ("sent", "Versendet"),
    ]
    subject = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    preheader = models.CharField(max_length=220, blank=True, default="")
    sender_name = models.CharField(max_length=140, blank=True, default="")
    greeting = models.CharField(max_length=200, blank=True, default="Liebe Vereinsmitglieder und Freunde,")
    intro_html = models.TextField(blank=True, default="")
    show_toc = models.BooleanField(default=True)
    selected_news_ids_json = models.JSONField(default=list, blank=True)
    selected_event_ids_json = models.JSONField(default=list, blank=True)
    event_notes_json = models.JSONField(default=dict, blank=True)
    sections_json = models.JSONField(default=list, blank=True)
    selected_doc_ids_json = models.JSONField(default=list, blank=True)
    quote_text = models.TextField(blank=True, default="")
    closing_text = models.CharField(max_length=180, blank=True, default="Herzliche Grüße")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="draft", db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    rendered_snapshot_html = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-sent_at", "-created_at", "-id"]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.subject)[:180] or "newsletter"
            cand = base
            idx = 2
            while NewsletterIssue.objects.filter(slug=cand).exclude(pk=self.pk).exists():
                cand = f"{base}-{idx}"
                idx += 1
            self.slug = cand
        super().save(*args, **kwargs)

    def __str__(self):
        return self.subject


class PageTemplate(models.Model):
    """Reusable public page blueprint (blocks + optional SiteConfig layout frame)."""

    CATEGORY_CHOICES = [
        ("startseite", "Startseite"),
        ("onepager", "Onepager"),
        ("landingpage", "Landingpage"),
        ("info", "Info / Über uns"),
        ("demo", "Demo / Showcase"),
    ]

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    category = models.CharField(max_length=24, choices=CATEGORY_CHOICES, default="startseite")
    description = models.CharField(max_length=240, blank=True, default="")
    blocks_json = models.JSONField(default=list, blank=True)
    layout_json = models.JSONField(default=dict, blank=True)
    is_builtin = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["category", "name", "id"]
        verbose_name = "Seiten-Vorlage"
        verbose_name_plural = "Seiten-Vorlagen"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:120] or "vorlage"
            cand = base
            idx = 2
            while PageTemplate.objects.filter(slug=cand).exclude(pk=self.pk).exists():
                cand = f"{base[:110]}-{idx}"
                idx += 1
            self.slug = cand
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name
