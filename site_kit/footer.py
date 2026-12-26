from __future__ import annotations

from copy import deepcopy
from datetime import date
import json

from django.urls import NoReverseMatch, reverse

FOOTER_LAYOUT_CHOICES: list[tuple[str, str]] = [
    ("centered", "Zentriert (Standard)"),
    ("split", "Zweispaltig (Text links, Links rechts)"),
    ("inline", "Kompakt in einer Zeile"),
    ("columns", "Mehrspaltig (3 Bereiche)"),
]

FOOTER_SEPARATOR_CHOICES: list[tuple[str, str]] = [
    ("plain", "Schlicht mit Abstand"),
    ("dot", "Mit Punkt (·)"),
    ("pipe", "Mit Trennstrich (|)"),
    ("pills", "Dezente Pill-Buttons"),
]

FOOTER_SURFACE_CHOICES: list[tuple[str, str]] = [
    ("default", "Standard (transparent + Linie)"),
    ("subtle", "Dezent abgesetzt (bg-body-tertiary)"),
    ("contrast", "Dunkel / Kontrast (bg-dark)"),
]

FOOTER_SPACING_CHOICES: list[tuple[str, str]] = [
    ("compact", "Kompakt"),
    ("normal", "Normal"),
    ("spacious", "Großzügig"),
]

FOOTER_TEXT_POSITION_CHOICES: list[tuple[str, str]] = [
    ("above", "Über den Links"),
    ("below", "Unter den Links"),
]

FOOTER_GROUP_CHOICES: list[tuple[str, str]] = [
    ("legal", "Rechtliches"),
    ("main", "Navigation / Links"),
]

SOCIAL_PLATFORM_CHOICES: list[tuple[str, str, str]] = [
    ("facebook", "Facebook", "bi-facebook"),
    ("instagram", "Instagram", "bi-instagram"),
    ("x", "X (Twitter)", "bi-twitter-x"),
    ("youtube", "YouTube", "bi-youtube"),
    ("linkedin", "LinkedIn", "bi-linkedin"),
    ("tiktok", "TikTok", "bi-tiktok"),
    ("whatsapp", "WhatsApp", "bi-whatsapp"),
    ("telegram", "Telegram", "bi-telegram"),
    ("mastodon", "Mastodon", "bi-mastodon"),
    ("bluesky", "Bluesky", "svg-bluesky"),
    ("pinterest", "Pinterest", "bi-pinterest"),
    ("github", "GitHub", "bi-github"),
    ("website", "Website", "bi-globe"),
]

SOCIAL_PLATFORM_MAP: dict[str, dict[str, str]] = {
    key: {"key": key, "label": label, "icon": icon}
    for key, label, icon in SOCIAL_PLATFORM_CHOICES
}

SOCIAL_POSITION_CHOICES: list[tuple[str, str]] = [
    ("below_links", "Unter den Links"),
    ("above_links", "Über den Links"),
    ("below_text", "Unter dem Text / Logo"),
    ("right", "Rechts neben den Links"),
]

SOCIAL_STYLE_CHOICES: list[tuple[str, str]] = [
    ("icons", "Nur Logos (schlicht)"),
    ("icons_circle", "Runde Logo-Buttons"),
    ("icons_label", "Logo + Name"),
]

SOCIAL_SIZE_CHOICES: list[tuple[str, str]] = [
    ("sm", "Klein"),
    ("md", "Mittel"),
    ("lg", "Groß"),
]

DEFAULT_FOOTER_ITEMS: list[dict[str, object]] = [
    {"key": "imprint", "label": "Impressum", "enabled": True, "order": 10, "group": "legal", "hint": "Systemseite /impressum/"},
    {"key": "privacy", "label": "Datenschutz", "enabled": True, "order": 20, "group": "legal", "hint": "Systemseite /datenschutz/"},
    {"key": "agb", "label": "AGB", "enabled": False, "order": 30, "group": "legal", "hint": "Seite mit Slug „agb“"},
    {"key": "widerruf", "label": "Widerruf", "enabled": False, "order": 40, "group": "legal", "hint": "Seite mit Slug „widerruf“"},
    {"key": "versand", "label": "Versand", "enabled": False, "order": 50, "group": "legal", "hint": "Seite mit Slug „versand“"},
    {"key": "rss", "label": "RSS", "enabled": False, "order": 60, "group": "main", "hint": "News-RSS-Feed"},
]

DEFAULT_FOOTER_CONFIG: dict[str, object] = {
    "layout": "centered",
    "separator": "plain",
    "surface": "default",
    "spacing": "normal",
    "text_position": "above",
    "show_logo": False,
    "show_tagline": False,
    "show_email": False,
    "show_back_to_top": False,
    "auto_year": False,
    "secondary_text": "",
    "social_position": "below_links",
    "social_style": "icons_circle",
    "social_size": "md",
    "social_links": [],
    "items": DEFAULT_FOOTER_ITEMS,
    "custom_links": [],
}

_PAGE_SLUGS_BY_KEY = {
    "agb": "agb",
    "widerruf": "widerruf",
    "versand": "versand",
}


def _safe_reverse(name: str, kwargs: dict | None = None, fallback: str = "#") -> str:
    try:
        return reverse(name, kwargs=kwargs)
    except NoReverseMatch:
        return fallback


def _safe_int(val, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _sanitize_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    low = u.lower()
    if low.startswith(("javascript:", "data:", "vbscript:")):
        return ""
    return u[:255]


def get_footer_config(site_cfg) -> dict:
    """Return normalized footer config merged with defaults."""
    raw = getattr(site_cfg, "footer_config_json", None)
    if not isinstance(raw, dict):
        raw = {}

    cfg = deepcopy(DEFAULT_FOOTER_CONFIG)
    if raw.get("layout") in dict(FOOTER_LAYOUT_CHOICES):
        cfg["layout"] = raw["layout"]
    if raw.get("separator") in dict(FOOTER_SEPARATOR_CHOICES):
        cfg["separator"] = raw["separator"]
    if raw.get("surface") in dict(FOOTER_SURFACE_CHOICES):
        cfg["surface"] = raw["surface"]
    if raw.get("spacing") in dict(FOOTER_SPACING_CHOICES):
        cfg["spacing"] = raw["spacing"]
    if raw.get("text_position") in dict(FOOTER_TEXT_POSITION_CHOICES):
        cfg["text_position"] = raw["text_position"]
    if raw.get("social_position") in dict(SOCIAL_POSITION_CHOICES):
        cfg["social_position"] = raw["social_position"]
    if raw.get("social_style") in dict(SOCIAL_STYLE_CHOICES):
        cfg["social_style"] = raw["social_style"]
    if raw.get("social_size") in dict(SOCIAL_SIZE_CHOICES):
        cfg["social_size"] = raw["social_size"]

    for flag in ("show_logo", "show_tagline", "show_email", "show_back_to_top", "auto_year"):
        if flag in raw:
            cfg[flag] = bool(raw.get(flag))

    cfg["secondary_text"] = str(raw.get("secondary_text") or "").strip()[:240]

    saved_items = raw.get("items")
    saved_map: dict[str, dict] = {}
    if isinstance(saved_items, list):
        for entry in saved_items:
            if isinstance(entry, dict) and entry.get("key"):
                saved_map[str(entry["key"])] = entry
    elif isinstance(saved_items, dict):
        for k, entry in saved_items.items():
            if isinstance(entry, dict):
                saved_map[str(k)] = entry

    merged_items: list[dict] = []
    for base in DEFAULT_FOOTER_ITEMS:
        key = str(base["key"])
        override = saved_map.get(key) or {}
        grp = str(override.get("group") or base["group"])
        if grp not in ("legal", "main"):
            grp = str(base["group"])
        merged_items.append({
            "key": key,
            "label": (str(override.get("label") or base["label"]).strip() or str(base["label"]))[:60],
            "enabled": bool(override["enabled"]) if "enabled" in override else bool(base["enabled"]),
            "order": _safe_int(override.get("order"), int(base["order"])),
            "group": grp,
            "hint": str(base["hint"]),
        })
    merged_items.sort(key=lambda x: (x["order"], x["key"]))
    cfg["items"] = merged_items

    custom_links: list[dict] = []
    raw_custom = raw.get("custom_links")
    if isinstance(raw_custom, list):
        for idx, cl in enumerate(raw_custom[:20]):
            if not isinstance(cl, dict):
                continue
            label = str(cl.get("label") or "").strip()[:60]
            url = _sanitize_url(str(cl.get("url") or ""))
            if not label or not url:
                continue
            grp = str(cl.get("group") or "main")
            if grp not in ("legal", "main"):
                grp = "main"
            custom_links.append({
                "label": label,
                "url": url,
                "new_tab": bool(cl.get("new_tab")),
                "group": grp,
                "order": _safe_int(cl.get("order"), 100 + idx * 10),
            })
    custom_links.sort(key=lambda x: (x["order"], x["label"].lower()))
    cfg["custom_links"] = custom_links

    social_links: list[dict] = []
    raw_social = raw.get("social_links")
    if isinstance(raw_social, list):
        for idx, sl in enumerate(raw_social[:16]):
            if not isinstance(sl, dict):
                continue
            plat = str(sl.get("platform") or "").strip().lower()
            meta = SOCIAL_PLATFORM_MAP.get(plat)
            if not meta:
                continue
            url = _sanitize_url(str(sl.get("url") or ""))
            if not url:
                continue
            label = (str(sl.get("label") or "").strip() or meta["label"])[:40]
            social_links.append({
                "platform": plat,
                "icon": meta["icon"],
                "label": label,
                "url": url,
                "order": _safe_int(sl.get("order"), (idx + 1) * 10),
            })
    social_links.sort(key=lambda x: (x["order"], x["platform"]))
    cfg["social_links"] = social_links
    return cfg


def resolve_footer_items_with_status(site_cfg) -> list[dict]:
    """Return all standard footer items annotated with resolved URL and page existence (for admin editor)."""
    from .models import PublicPage

    existing_slugs = set(
        PublicPage.objects.filter(slug__in=list(_PAGE_SLUGS_BY_KEY.values()), is_published=True)
        .values_list("slug", flat=True)
    )
    cfg = get_footer_config(site_cfg)
    result = []
    for item in cfg["items"]:
        key = item["key"]
        if key == "imprint":
            url = _safe_reverse("site_kit:imprint", fallback="/impressum/")
            exists = True
        elif key == "privacy":
            url = _safe_reverse("site_kit:privacy", fallback="/datenschutz/")
            exists = True
        elif key == "rss":
            url = _safe_reverse("site_kit:news_rss", fallback="/news/rss/")
            exists = True
        else:
            slug = _PAGE_SLUGS_BY_KEY.get(key, key)
            url = _safe_reverse("site_kit:page_detail", kwargs={"slug": slug}, fallback=f"/{slug}/")
            exists = slug in existing_slugs
        result.append({**item, "url": url, "page_exists": exists})
    return result


def resolve_footer_context(site_cfg, request=None) -> dict:
    """Build template context dict for partials/_public_footer.html."""
    cfg = get_footer_config(site_cfg)
    links: list[dict] = []

    for item in cfg["items"]:
        if not item["enabled"]:
            continue
        key = item["key"]
        if key == "imprint":
            url = _safe_reverse("site_kit:imprint", fallback="/impressum/")
        elif key == "privacy":
            url = _safe_reverse("site_kit:privacy", fallback="/datenschutz/")
        elif key == "rss":
            url = _safe_reverse("site_kit:news_rss", fallback="/news/rss/")
        else:
            slug = _PAGE_SLUGS_BY_KEY.get(key, key)
            url = _safe_reverse("site_kit:page_detail", kwargs={"slug": slug}, fallback=f"/{slug}/")
        links.append({
            "key": key,
            "label": item["label"],
            "url": url,
            "new_tab": False,
            "group": item["group"],
            "order": item["order"],
        })

    for cl in cfg["custom_links"]:
        links.append({
            "key": "custom",
            "label": cl["label"],
            "url": cl["url"],
            "new_tab": cl["new_tab"],
            "group": cl["group"],
            "order": cl["order"],
        })

    links.sort(key=lambda x: (x["order"], x["label"].lower()))

    main_links = [lnk for lnk in links if lnk["group"] == "main"]
    legal_links = [lnk for lnk in links if lnk["group"] != "main"]

    base_text = (getattr(site_cfg, "footer_text", "") or getattr(site_cfg, "site_name", "") or "").strip()
    year_str = str(date.today().year)
    if cfg["auto_year"] and base_text and year_str not in base_text:
        if base_text.startswith("©"):
            display_text = f"{base_text} {year_str}"
        else:
            display_text = f"© {year_str} {base_text}"
    elif cfg["auto_year"] and not base_text:
        display_text = f"© {year_str}"
    else:
        display_text = base_text

    spacing_cls = {
        "compact": "py-3 small",
        "spacious": "py-5",
    }.get(cfg["spacing"], "py-4 small")

    surface_cls = {
        "subtle": "border-top bg-body-tertiary text-body-secondary",
        "contrast": "bg-dark text-light border-top border-secondary border-opacity-25",
    }.get(cfg["surface"], "border-top text-muted")

    is_contrast = cfg["surface"] == "contrast"
    link_cls = (
        "link-light link-opacity-75 link-opacity-100-hover text-decoration-none"
        if is_contrast
        else "text-reset text-decoration-none link-underline-opacity-0 link-underline-opacity-75-hover"
    )
    pill_cls = (
        "btn btn-sm btn-outline-light rounded-pill py-0 px-2"
        if is_contrast
        else "btn btn-sm btn-outline-secondary rounded-pill py-0 px-2"
    )
    social_icon_size = {"sm": 15, "lg": 22}.get(cfg["social_size"], 18)
    social_btn_dim = {"sm": "1.9rem", "lg": "2.6rem"}.get(cfg["social_size"], "2.25rem")

    return {
        "cfg": cfg,
        "display_text": display_text,
        "links": links,
        "main_links": main_links,
        "legal_links": legal_links,
        "social_links": cfg["social_links"],
        "social_icon_size": social_icon_size,
        "social_btn_dim": social_btn_dim,
        "spacing_cls": spacing_cls,
        "surface_cls": surface_cls,
        "link_cls": link_cls,
        "pill_cls": pill_cls,
        "is_contrast": is_contrast,
    }


def parse_footer_config_post(post_data) -> dict:
    """Parse POST payload from the site_kit Footer editor tab into a sanitized dict."""
    layout = str(post_data.get("footer_layout") or "centered").strip()
    if layout not in dict(FOOTER_LAYOUT_CHOICES):
        layout = "centered"
    separator = str(post_data.get("footer_separator") or "plain").strip()
    if separator not in dict(FOOTER_SEPARATOR_CHOICES):
        separator = "plain"
    surface = str(post_data.get("footer_surface") or "default").strip()
    if surface not in dict(FOOTER_SURFACE_CHOICES):
        surface = "default"
    spacing = str(post_data.get("footer_spacing") or "normal").strip()
    if spacing not in dict(FOOTER_SPACING_CHOICES):
        spacing = "normal"
    text_position = str(post_data.get("footer_text_position") or "above").strip()
    if text_position not in dict(FOOTER_TEXT_POSITION_CHOICES):
        text_position = "above"
    social_position = str(post_data.get("footer_social_position") or "below_links").strip()
    if social_position not in dict(SOCIAL_POSITION_CHOICES):
        social_position = "below_links"
    social_style = str(post_data.get("footer_social_style") or "icons_circle").strip()
    if social_style not in dict(SOCIAL_STYLE_CHOICES):
        social_style = "icons_circle"
    social_size = str(post_data.get("footer_social_size") or "md").strip()
    if social_size not in dict(SOCIAL_SIZE_CHOICES):
        social_size = "md"

    items: list[dict] = []
    for base in DEFAULT_FOOTER_ITEMS:
        key = str(base["key"])
        grp = str(post_data.get(f"item_{key}_group") or base["group"]).strip()
        if grp not in ("legal", "main"):
            grp = str(base["group"])
        label = str(post_data.get(f"item_{key}_label") or base["label"]).strip()[:60] or str(base["label"])
        items.append({
            "key": key,
            "label": label,
            "enabled": post_data.get(f"item_{key}_enabled") == "on",
            "order": _safe_int(post_data.get(f"item_{key}_order"), int(base["order"])),
            "group": grp,
        })
    items.sort(key=lambda x: (x["order"], x["key"]))

    custom_links: list[dict] = []
    raw_custom_json = (post_data.get("custom_links_json") or "").strip()
    if raw_custom_json:
        try:
            parsed = json.loads(raw_custom_json)
            if isinstance(parsed, list):
                for idx, cl in enumerate(parsed[:20]):
                    if not isinstance(cl, dict):
                        continue
                    label = str(cl.get("label") or "").strip()[:60]
                    url = _sanitize_url(str(cl.get("url") or ""))
                    if not label or not url:
                        continue
                    grp = str(cl.get("group") or "main")
                    if grp not in ("legal", "main"):
                        grp = "main"
                    custom_links.append({
                        "label": label,
                        "url": url,
                        "new_tab": bool(cl.get("new_tab")),
                        "group": grp,
                        "order": _safe_int(cl.get("order"), 100 + idx * 10),
                    })
        except (TypeError, ValueError):
            pass

    social_links: list[dict] = []
    raw_social_json = (post_data.get("social_links_json") or "").strip()
    if raw_social_json:
        try:
            parsed_s = json.loads(raw_social_json)
            if isinstance(parsed_s, list):
                for idx, sl in enumerate(parsed_s[:16]):
                    if not isinstance(sl, dict):
                        continue
                    plat = str(sl.get("platform") or "").strip().lower()
                    meta = SOCIAL_PLATFORM_MAP.get(plat)
                    if not meta:
                        continue
                    url = _sanitize_url(str(sl.get("url") or ""))
                    if not url:
                        continue
                    label = (str(sl.get("label") or "").strip() or meta["label"])[:40]
                    social_links.append({
                        "platform": plat,
                        "label": label,
                        "url": url,
                        "order": _safe_int(sl.get("order"), (idx + 1) * 10),
                    })
        except (TypeError, ValueError):
            pass

    return {
        "layout": layout,
        "separator": separator,
        "surface": surface,
        "spacing": spacing,
        "text_position": text_position,
        "show_logo": post_data.get("footer_show_logo") == "on",
        "show_tagline": post_data.get("footer_show_tagline") == "on",
        "show_email": post_data.get("footer_show_email") == "on",
        "show_back_to_top": post_data.get("footer_show_back_to_top") == "on",
        "auto_year": post_data.get("footer_auto_year") == "on",
        "secondary_text": str(post_data.get("footer_secondary_text") or "").strip()[:240],
        "social_position": social_position,
        "social_style": social_style,
        "social_size": social_size,
        "social_links": social_links,
        "items": items,
        "custom_links": custom_links,
    }


def resolve_footer_preview_theme(site_cfg) -> dict:
    """Compute scoped CSS color tokens for the footer live preview matching the public website theme."""
    wt_locked = bool(getattr(site_cfg, "website_theme_locked", False))
    wt_json = getattr(site_cfg, "website_theme_json", None)
    if wt_locked and isinstance(wt_json, dict) and wt_json:
        try:
            from design_studio.engine import compute_theme_palette, normalize_settings

            ts = normalize_settings(wt_json)
            p = compute_theme_palette(
                c1=ts["c1"],
                c2=ts["c2"],
                mood_key=ts["mood"],
                bg_mode=ts["bg_mode"],
                bg_custom=ts["bg_custom"],
                state_overrides=ts.get("state_overrides"),
                table_header_color=ts.get("table_header_color", ""),
                ui_tokens=ts.get("ui_tokens"),
                contrast_mode=ts.get("contrast_mode", "balanced"),
            )
            return {
                "has_custom_theme": True,
                "label": f"{ts.get('mood', 'modern')} · {ts.get('c1', '')}".strip(" ·"),
                "bg": p.get("background_color", "#ffffff"),
                "subtle_bg": p.get("sidebar_bg_color") or p.get("table_body_bg_color") or "#f8f9fa",
                "text": p.get("text_color", "#212529"),
                "primary": p.get("primary_color", "#0d6efd"),
                "border": p.get("table_border_color", "#dee2e6"),
            }
        except Exception:
            pass
    return {
        "has_custom_theme": False,
        "label": "Design-Kit-Theme",
        "bg": "",
        "subtle_bg": "",
        "text": "",
        "primary": "",
        "border": "",
    }
