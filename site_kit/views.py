from functools import wraps
import html
from html.parser import HTMLParser
import json
import re

escape = html.escape

import logging
from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from .footer import (
    FOOTER_GROUP_CHOICES,
    FOOTER_LAYOUT_CHOICES,
    FOOTER_SEPARATOR_CHOICES,
    FOOTER_SPACING_CHOICES,
    FOOTER_SURFACE_CHOICES,
    FOOTER_TEXT_POSITION_CHOICES,
    SOCIAL_PLATFORM_CHOICES,
    SOCIAL_POSITION_CHOICES,
    SOCIAL_SIZE_CHOICES,
    SOCIAL_STYLE_CHOICES,
    get_footer_config,
    parse_footer_config_post,
    resolve_footer_context,
    resolve_footer_items_with_status,
    resolve_footer_preview_theme,
)
from .models import PageBlock, PublicPage, SiteConfig


logger = logging.getLogger(__name__)


def _has_site_editor_access(user) -> bool:
    from design_studio.permissions import user_has_role
    return user_has_role(user, "editorial")


def _has_site_config_access(user) -> bool:
    from design_studio.permissions import user_has_role
    return user_has_role(user, "management")


def _editor_required(view_func):
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not _has_site_editor_access(request.user):
            return HttpResponseForbidden("Redakteurs- oder Admin-Zugriff erforderlich.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def _get_program_nav_state(nav_keys: set[str]) -> tuple[bool, str]:
    show_default_program_nav = False
    program_nav_label = "Programm"
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import OfferingTemplate, Program
            from cal_kit.services import get_cal_profile_labels
            has_programs = Program.objects.filter(is_public=True).exists()
            if "programm" not in nav_keys and "jahresprogramm" not in nav_keys and (has_programs or OfferingTemplate.objects.filter(show_in_program=True).exists()):
                show_default_program_nav = True
            program_nav_label = "Angebote & Programme" if has_programs else (get_cal_profile_labels().get("program_title") or "Programm")
        except Exception:
            pass
    return show_default_program_nav, program_nav_label


def _build_web_menu_items(cfg: SiteConfig, nav_pages, show_news: bool, show_events: bool, show_program: bool, program_label: str) -> tuple[list[dict], dict]:
    nav_cfg = cfg.nav_config_json if isinstance(cfg.nav_config_json, dict) else {}
    saved_items = nav_cfg.get("items") if isinstance(nav_cfg.get("items"), dict) else {}

    base = [
        {
            "key": "home",
            "url": reverse("site_kit:home"),
            "default_label": cfg.home_nav_label or "Start",
            "default_icon": "bi-house-door",
            "default_display": "icon_only" if cfg.home_nav_mode == "icon" else "icon_text",
            "default_visible": cfg.home_nav_mode != "off",
            "match_url_names": ("home",),
            "page_id": None,
        }
    ]
    for p in nav_pages:
        if p.is_home or p.slug in ("news", "termine", "programm", "sys-bilder") or p.slug.startswith("programm-"):
            continue
        base.append({
            "key": f"page:{p.slug}",
            "url": reverse("site_kit:page_detail", args=[p.slug]),
            "default_label": p.title,
            "default_icon": "bi-file-earmark-text",
            "default_display": "text_only",
            "default_visible": True,
            "match_url_names": (),
            "page_id": p.id,
        })
    if show_news:
        base.append({
            "key": "news",
            "url": reverse("site_kit:news_list"),
            "default_label": "News",
            "default_icon": "bi-newspaper",
            "default_display": "text_only",
            "default_visible": True,
            "match_url_names": ("news_list", "news_detail", "news_archive"),
            "page_id": None,
        })
    if show_events:
        base.append({
            "key": "termine",
            "url": reverse("site_kit:events_list"),
            "default_label": "Termine",
            "default_icon": "bi-calendar-event",
            "default_display": "text_only",
            "default_visible": True,
            "match_url_names": ("events_list", "event_detail"),
            "page_id": None,
        })
    if apps.is_installed("list_kit"):
        base.append({
            "key": "bilder",
            "url": reverse("site_kit:images_hub"),
            "default_label": "Bilder",
            "default_icon": "bi-images",
            "default_display": "text_only",
            "default_visible": True,
            "match_url_names": ("images_hub",),
            "page_id": None,
        })
    if show_program:
        base.append({
            "key": "programm",
            "url": reverse("site_kit:annual_program"),
            "default_label": program_label,
            "default_icon": "bi-journal-richtext",
            "default_display": "text_only",
            "default_visible": True,
            "match_url_names": ("annual_program", "program_detail", "program_standard"),
            "page_id": None,
        })
        if apps.is_installed("cal_kit"):
            try:
                from cal_kit.models import OfferingTemplate, Program
                pub_progs = list(Program.objects.filter(is_public=True, show_in_nav=True))
                for prog in pub_progs:
                    base.append({
                        "key": f"program:{prog.slug}",
                        "url": reverse("site_kit:program_detail", args=[prog.slug]),
                        "default_label": prog.title,
                        "default_icon": "bi-journal-richtext",
                        "default_display": "text_only",
                        "default_visible": True,
                        "default_parent_key": "programm",
                        "match_url_names": (),
                        "page_id": None,
                    })
                if pub_progs and OfferingTemplate.objects.filter(show_in_program=True, is_active=True, program__isnull=True).exists():
                    base.append({
                        "key": "program:standard",
                        "url": reverse("site_kit:program_standard"),
                        "default_label": "Allgemeine Angebote",
                        "default_icon": "bi-collection",
                        "default_display": "text_only",
                        "default_visible": True,
                        "default_parent_key": "programm",
                        "match_url_names": (),
                        "page_id": None,
                    })
            except Exception:
                logger.exception("site_kit handled exception")

    if apps.is_installed("commerce_kit"):
        try:
            from commerce_kit.models import CommerceSettings
            if CommerceSettings.get_solo().enable_shop and getattr(cfg, "shop_mode", "page") != "home":
                base.append({
                    "key": "shop",
                    "url": reverse("site_kit:shop"),
                    "default_label": "Shop",
                    "default_icon": "bi-bag",
                    "default_display": "text_only",
                    "default_visible": True,
                    "match_url_names": ("shop", "shop_checkout"),
                    "page_id": None,
                })
        except Exception:
            pass

    if apps.is_installed("community_kit"):
        try:
            comm_url = reverse("community_kit:feed")
            base.append({
                "key": "community",
                "url": comm_url,
                "default_label": "Community",
                "default_icon": "bi-people",
                "default_display": "text_only",
                "default_visible": True,
                "match_url_names": ("feed", "post_detail", "post_create", "post_edit", "profile_edit", "profile_detail"),
                "page_id": None,
            })
        except Exception:
            pass

    resolved = []
    for idx, item in enumerate(base):
        ov = saved_items.get(item["key"]) if isinstance(saved_items.get(item["key"]), dict) else {}
        disp = (ov.get("display") or item["default_display"]).strip()
        if disp not in ("text_only", "icon_text", "icon_only"):
            disp = item["default_display"]
        icon = (ov.get("icon") if "icon" in ov else item["default_icon"]) or ""
        label = (ov.get("label") or "").strip()[:40] or item["default_label"]
        visible = bool(ov.get("visible", item["default_visible"]))
        try:
            order = int(ov.get("order", (idx + 1) * 10))
        except (TypeError, ValueError):
            order = (idx + 1) * 10
        raw_parent = ov.get("parent_key") if "parent_key" in ov else item.get("default_parent_key", "")
        parent_key = (raw_parent or "").strip()[:80]
        resolved.append({
            **item,
            "label": label,
            "icon": icon,
            "display": disp,
            "visible": visible,
            "order": order,
            "parent_key": parent_key if parent_key != item["key"] else "",
        })
    resolved.sort(key=lambda x: x["order"])

    style = (nav_cfg.get("style") or "inherit").strip()
    align = (nav_cfg.get("align") or "left").strip()
    active_style = (nav_cfg.get("active_style") or "pill").strip()
    overflow_mode = (nav_cfg.get("overflow_mode") or "wrap").strip()
    logo_size = (nav_cfg.get("logo_size") or "sm").strip()
    logo_shape = (nav_cfg.get("logo_shape") or "rounded").strip()
    logo_bg = (nav_cfg.get("logo_bg") or "none").strip()
    nav_padding = (nav_cfg.get("nav_padding") or "normal").strip()
    sticky_mode = (nav_cfg.get("sticky_mode") or "smart").strip()
    user_style = (nav_cfg.get("user_style") or "split").strip()
    cta_style = (nav_cfg.get("cta_style") or "primary").strip()
    action_position = (nav_cfg.get("action_position") or "below_nav").strip()
    action_align = (nav_cfg.get("action_align") or "right").strip()
    action_icon = str(nav_cfg.get("action_icon") if nav_cfg.get("action_icon") is not None else "bi-heart-fill").strip()
    action_style = (nav_cfg.get("action_style") or "link").strip()
    allowed_action_icons = ("", "bi-heart-fill", "bi-star-fill", "bi-calendar-event", "bi-envelope-fill", "bi-megaphone-fill")
    style_cfg = {
        "style": style if style in ("inherit", "glass", "gradient", "flat", "solid") else "inherit",
        "align": align if align in ("left", "center", "right") else "left",
        "active_style": active_style if active_style in ("pill", "underline", "bold") else "pill",
        "overflow_mode": overflow_mode if overflow_mode in ("wrap", "auto_more", "single") else "wrap",
        "show_logo": bool(nav_cfg.get("show_logo", True)),
        "show_site_name": bool(nav_cfg.get("show_site_name", True)),
        "brand_title": str(nav_cfg.get("brand_title") or "").strip()[:80],
        "logo_size": logo_size if logo_size in ("sm", "md", "lg", "xl") else "sm",
        "logo_shape": logo_shape if logo_shape in ("rounded", "square", "circle", "pill") else "rounded",
        "logo_bg": logo_bg if logo_bg in ("none", "light_badge", "glass_badge") else "none",
        "nav_padding": nav_padding if nav_padding in ("normal", "compact", "flush", "flush_edge") else "normal",
        "sticky_mode": sticky_mode if sticky_mode in ("smart", "always", "off") else "smart",
        "user_style": user_style if user_style in ("split", "avatar") else "split",
        "cta_label": str(nav_cfg.get("cta_label") or "").strip()[:40],
        "cta_url": str(nav_cfg.get("cta_url") or "").strip()[:160],
        "cta_style": cta_style if cta_style in ("primary", "gradient", "outline") else "primary",
        "action_label": str(nav_cfg.get("action_label") or "").strip()[:60],
        "action_url": str(nav_cfg.get("action_url") or "").strip()[:200],
        "action_position": action_position if action_position in ("below_nav", "top_bar") else "below_nav",
        "action_align": action_align if action_align in ("right", "center", "left") else "right",
        "action_icon": action_icon if action_icon in allowed_action_icons else "",
        "action_style": action_style if action_style in ("link", "primary", "outline", "gradient") else "link",
        "action_new_tab": bool(nav_cfg.get("action_new_tab", False)),
    }
    return resolved, style_cfg


def get_web_menu_studio_context() -> dict:
    cfg = SiteConfig.get_solo()
    nav_pages = list(PublicPage.objects.filter(is_published=True, show_in_nav=True))
    nav_keys = {p.slug.lower() for p in nav_pages if not p.is_home} | {
        p.title.strip().lower() for p in nav_pages if not p.is_home
    }
    show_program, program_label = _get_program_nav_state(nav_keys)
    items, style_cfg = _build_web_menu_items(
        cfg,
        nav_pages,
        show_news="news" not in nav_keys,
        show_events="termine" not in nav_keys,
        show_program=show_program,
        program_label=program_label,
    )
    return {
        "web_menu_studio_items": items,
        "web_menu_studio_cfg": style_cfg,
    }


def save_web_menu_config(payload: dict) -> None:
    if not isinstance(payload, dict):
        return
    cfg = SiteConfig.get_solo()
    style = (payload.get("style") or "inherit").strip()
    align = (payload.get("align") or "left").strip()
    active_style = (payload.get("active_style") or "pill").strip()
    overflow_mode = (payload.get("overflow_mode") or "wrap").strip()
    raw_items = payload.get("items") if isinstance(payload.get("items"), dict) else {}
    clean_items = {}
    for key, val in raw_items.items():
        if not isinstance(val, dict) or not isinstance(key, str):
            continue
        disp = (val.get("display") or "text_only").strip()
        if disp not in ("text_only", "icon_text", "icon_only"):
            disp = "text_only"
        pkey = str(val.get("parent_key") or "").strip()[:80]
        if pkey == key:
            pkey = ""
        clean_items[key[:80]] = {
            "label": str(val.get("label") or "").strip()[:40],
            "icon": str(val.get("icon") or "").strip()[:40],
            "display": disp,
            "parent_key": pkey,
            "visible": bool(val.get("visible", True)),
            "order": int(val.get("order") or 0),
        }
    logo_size = (payload.get("logo_size") or "sm").strip()
    logo_shape = (payload.get("logo_shape") or "rounded").strip()
    logo_bg = (payload.get("logo_bg") or "none").strip()
    nav_padding = (payload.get("nav_padding") or "normal").strip()
    sticky_mode = (payload.get("sticky_mode") or "smart").strip()
    user_style = (payload.get("user_style") or "split").strip()
    cta_style = (payload.get("cta_style") or "primary").strip()
    action_position = (payload.get("action_position") or "below_nav").strip()
    action_align = (payload.get("action_align") or "right").strip()
    action_icon = str(payload.get("action_icon") if payload.get("action_icon") is not None else "bi-heart-fill").strip()
    action_style = (payload.get("action_style") or "link").strip()
    allowed_action_icons = ("", "bi-heart-fill", "bi-star-fill", "bi-calendar-event", "bi-envelope-fill", "bi-megaphone-fill")
    cfg.nav_config_json = {
        "style": style if style in ("inherit", "glass", "gradient", "flat", "solid") else "inherit",
        "align": align if align in ("left", "center", "right") else "left",
        "active_style": active_style if active_style in ("pill", "underline", "bold") else "pill",
        "overflow_mode": overflow_mode if overflow_mode in ("wrap", "auto_more", "single") else "wrap",
        "show_logo": bool(payload.get("show_logo", True)),
        "show_site_name": bool(payload.get("show_site_name", True)),
        "brand_title": str(payload.get("brand_title") or "").strip()[:80],
        "logo_size": logo_size if logo_size in ("sm", "md", "lg", "xl") else "sm",
        "logo_shape": logo_shape if logo_shape in ("rounded", "square", "circle", "pill") else "rounded",
        "logo_bg": logo_bg if logo_bg in ("none", "light_badge", "glass_badge") else "none",
        "nav_padding": nav_padding if nav_padding in ("normal", "compact", "flush", "flush_edge") else "normal",
        "sticky_mode": sticky_mode if sticky_mode in ("smart", "always", "off") else "smart",
        "user_style": user_style if user_style in ("split", "avatar") else "split",
        "cta_label": str(payload.get("cta_label") or "").strip()[:40],
        "cta_url": str(payload.get("cta_url") or "").strip()[:160],
        "cta_style": cta_style if cta_style in ("primary", "gradient", "outline") else "primary",
        "action_label": str(payload.get("action_label") or "").strip()[:60],
        "action_url": str(payload.get("action_url") or "").strip()[:200],
        "action_position": action_position if action_position in ("below_nav", "top_bar") else "below_nav",
        "action_align": action_align if action_align in ("right", "center", "left") else "right",
        "action_icon": action_icon if action_icon in allowed_action_icons else "",
        "action_style": action_style if action_style in ("link", "primary", "outline", "gradient") else "link",
        "action_new_tab": bool(payload.get("action_new_tab", False)),
        "items": clean_items,
    }
    home_ov = clean_items.get("home")
    if isinstance(home_ov, dict):
        if not home_ov.get("visible", True):
            cfg.home_nav_mode = "off"
        elif home_ov.get("display") == "icon_only":
            cfg.home_nav_mode = "icon"
        else:
            cfg.home_nav_mode = "icon_text"
        if home_ov.get("label"):
            cfg.home_nav_label = home_ov["label"]
    cfg.save()


DEFAULT_FEEDS_CONFIG = {
    "events_card_cols": 3,
    "events_show_switcher": True,
    "events_show_location": True,
    "events_show_instructor": True,
    "events_show_seats": True,
    "events_show_category_filter": True,
    "events_show_ical": True,
    "news_layout": "grid_3",
    "news_image_position": "top",
    "news_detail_layout": "cover_text_gallery",
    "news_per_page": 18,
    "news_highlight_first": False,
    "news_show_date": True,
    "news_show_excerpt": True,
    "news_show_archive_btn": True,
    "news_show_rss": False,
    "images_layout": "albums",
    "images_include_galleries": True,
    "images_include_artworks": True,
    "images_include_lists": False,
    "images_include_news": False,
    "images_show_filters": True,
    "images_show_tags": True,
    "images_show_artists": True,
    "images_show_search": True,
    "images_show_switcher": True,
    "images_show_credit": True,
    "images_per_page": 36,
    "person_photo_shape": "rounded",
    "person_photo_size": "md",
    "person_photo_position": "top",
    "person_show_roles": True,
    "person_show_job_title": True,
    "person_show_email": True,
    "person_show_phone": True,
    "person_show_website": True,
    "person_show_bio": True,
    "person_show_upcoming_events": True,
    "person_show_past_events": True,
    "person_hide_empty_sections": True,
    "person_show_docs": True,
    "person_show_artworks": True,
    "person_artworks_cols": 3,
}


def _get_feeds_config(cfg: SiteConfig) -> dict:
    raw = getattr(cfg, "feeds_config_json", None)
    out = dict(DEFAULT_FEEDS_CONFIG)
    if isinstance(raw, dict):
        for k, dv in DEFAULT_FEEDS_CONFIG.items():
            if k in raw:
                v = raw[k]
                if isinstance(dv, bool):
                    out[k] = bool(v)
                elif isinstance(dv, int):
                    try:
                        out[k] = int(v)
                    except (TypeError, ValueError):
                        out[k] = dv
                else:
                    out[k] = str(v) if v is not None else dv
    if out["events_card_cols"] not in (2, 3):
        out["events_card_cols"] = 3
    if out["news_layout"] not in ("grid_3", "grid_2", "magazine", "list"):
        out["news_layout"] = "grid_3"
    if out["news_image_position"] not in ("top", "left", "right", "none"):
        out["news_image_position"] = "top"
    if out["news_detail_layout"] not in ("cover_text_gallery", "cover_top_text_gallery", "cover_gallery_text"):
        out["news_detail_layout"] = "cover_text_gallery"
    if out["news_per_page"] not in (6, 12, 18, 24):
        out["news_per_page"] = 18
    return out


def _resolve_context_intern_target(request, cfg: SiteConfig, page: PublicPage | None = None) -> tuple[str, str]:
    default_url = (getattr(cfg, "member_app_url", "") or "/app/").strip() or "/app/"
    default_label = "Interner Bereich"
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return default_url, default_label

    is_editor = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False) or _has_site_editor_access(user))
    rm = getattr(request, "resolver_match", None)
    url_name = getattr(rm, "url_name", "") if rm else ""
    kwargs = getattr(rm, "kwargs", {}) if rm else {}

    try:
        # 1. Startseite & Inhaltsseiten
        if url_name in ("home", "page_detail") and page and getattr(page, "id", None) and is_editor:
            return reverse("site_kit:page_edit", args=[page.id]), f"Intern: Seite „{page.title}“ bearbeiten"

        # 2. News-Detail -> direkt in den Beitrags-Editor
        if url_name == "news_detail" and is_editor and apps.is_installed("list_kit"):
            slug = kwargs.get("slug") or ""
            from list_kit.models import Entry
            entry = Entry.objects.filter(slug=slug).first() or (Entry.objects.filter(pk=int(slug)).first() if str(slug).isdigit() else None)
            if entry:
                return reverse("list_kit:entry_editor_edit", args=[entry.collection_id, entry.id]), "Intern: Beitrag bearbeiten"

        # 3. News-Liste / Archiv -> Redaktions-Cockpit
        if url_name in ("news_list", "news_archive") and is_editor:
            return reverse("site_kit:cockpit"), "Intern: Redaktions-Cockpit"

        # 4. Termin-Detail -> direkt in den Termin-Editor
        if url_name == "event_detail" and is_editor and apps.is_installed("cal_kit"):
            ev_pk = kwargs.get("pk")
            if ev_pk:
                return reverse("cal_kit:event_editor_edit", args=[ev_pk]), "Intern: Termin bearbeiten"

        # 5. Termin-Liste -> Kalender
        if url_name == "events_list" and is_editor and apps.is_installed("cal_kit"):
            return reverse("cal_kit:calendar"), "Intern: Kalender öffnen"

        # 6. Konkretes Programm -> Kursvorlagen dieses Programms
        if url_name in ("program_detail", "program_detail_terms") and is_editor and apps.is_installed("cal_kit"):
            pslug = kwargs.get("program_slug") or ""
            from cal_kit.models import Program
            prog = Program.objects.filter(slug=pslug).first()
            if prog:
                return f"{reverse('cal_kit:offering_list')}?program={prog.id}", f"Intern: Kursvorlagen ({prog.title})"
            return reverse("cal_kit:offering_list"), "Intern: Kursvorlagen"

        # 7. Programm-Hub -> Programme verwalten
        if url_name in ("annual_program", "program_standard", "program_terms") and is_editor and apps.is_installed("cal_kit"):
            return reverse("cal_kit:program_list"), "Intern: Programme verwalten"

        # 8. Newsletter-Detail -> Newsletter-Editor
        if url_name == "newsletter_detail" and is_editor:
            from .models import NewsletterIssue
            iss = NewsletterIssue.objects.filter(slug=kwargs.get("slug") or "").first()
            if iss:
                return reverse("site_kit:newsletter_editor", args=[iss.id]), "Intern: Newsletter bearbeiten"

        # 9. Newsletter-Archiv -> Newsletter-Verwaltung
        if url_name == "newsletter_archive" and is_editor:
            return reverse("site_kit:newsletter_manage"), "Intern: Newsletter verwalten"

        # 10. Dozenten / Personen -> Personen-Verwaltung
        if url_name in ("lecturers_list", "person_detail") and is_editor and apps.is_installed("domain_kit"):
            return reverse("domain_kit:persons"), "Intern: Personen verwalten"

        # 11. Impressum / Datenschutz -> Einstellungen & Rechtliches
        if url_name in ("imprint", "privacy") and is_editor:
            return f"{reverse('site_kit:manage')}?tab=settings", "Intern: Rechtliches & Einstellungen"
    except Exception:
        pass

    return default_url, default_label


def _site_feature_enabled(key: str, default: bool = True) -> bool:
    try:
        from design_studio.features import feature_enabled
        return bool(feature_enabled(key, default=default))
    except Exception:
        return bool(default)


def _page_disabled_feature_label(slug: str) -> str:
    s = (slug or "").strip().lower()
    if (s == "programm" or s.startswith("programm-")) and not _site_feature_enabled("programs"):
        return "Feature deaktiviert (Programme)"
    if s == "termine" and not _site_feature_enabled("public_events"):
        return "Feature deaktiviert (Termine)"
    if s == "news" and not _site_feature_enabled("public_news"):
        return "Feature deaktiviert (News)"
    return ""


def _public_base_context(request, page: PublicPage | None = None) -> dict:
    request._ds_is_public_website = True
    cfg = SiteConfig.get_solo()
    feat_programs = _site_feature_enabled("programs")
    feat_events = _site_feature_enabled("public_events")
    feat_news = _site_feature_enabled("public_news")
    nav_pages = [
        p for p in PublicPage.objects.filter(is_published=True, show_in_nav=True)
        if not _page_disabled_feature_label(p.slug)
    ]
    nav_keys = {p.slug.lower() for p in nav_pages if not p.is_home} | {
        p.title.strip().lower() for p in nav_pages if not p.is_home
    }
    can_access_internal = False
    if request.user.is_authenticated:
        if getattr(request.user, "is_staff", False) or getattr(request.user, "is_superuser", False) or _has_site_editor_access(request.user):
            can_access_internal = True
        elif apps.is_installed("domain_kit"):
            try:
                from domain_kit.services import has_any_domain_access
                can_access_internal = has_any_domain_access(request.user)
            except Exception:
                can_access_internal = False

    show_default_program_nav, program_nav_label = (
        _get_program_nav_state(nav_keys) if feat_programs else (False, "Programm")
    )
    web_items_flat, web_style = _build_web_menu_items(
        cfg,
        nav_pages,
        show_news=feat_news and ("news" not in nav_keys),
        show_events=feat_events and ("termine" not in nav_keys),
        show_program=show_default_program_nav,
        program_label=program_nav_label,
    )
    visible_web = [w for w in web_items_flat if w.get("visible")]
    web_by_key = {w["key"]: w for w in visible_web}
    for w in visible_web:
        w["children"] = []
        w["child_page_ids"] = []
        w["child_match_url_names"] = []
    web_items = []
    for w in visible_web:
        pk = w.get("parent_key") or ""
        parent = web_by_key.get(pk) if pk and pk != w["key"] else None
        if parent and not parent.get("parent_key"):
            parent["children"].append(w)
            if w.get("page_id"):
                parent["child_page_ids"].append(w["page_id"])
            parent["child_match_url_names"].extend(w.get("match_url_names") or ())
        else:
            web_items.append(w)

    context_intern_url, context_intern_label = _resolve_context_intern_target(request, cfg, page=page)
    ctx = {
        "site_cfg": cfg,
        "footer_ctx": resolve_footer_context(cfg, request=request),
        "feeds_cfg": _get_feeds_config(cfg),
        "context_intern_url": context_intern_url,
        "context_intern_label": context_intern_label,
        "public_nav_pages": nav_pages,
        "show_default_news_nav": feat_news and ("news" not in nav_keys),
        "show_default_events_nav": feat_events and ("termine" not in nav_keys),
        "show_default_program_nav": show_default_program_nav,
        "program_nav_label": program_nav_label,
        "public_web_menu_items": web_items,
        "public_web_menu_style": web_style,
        "page": page,
        "can_access_internal": can_access_internal,
    }
    genre_key = (getattr(page, "genre", "") or cfg.default_genre or "").strip()
    if genre_key:
        try:
            from design_studio.genres import get_genre_definition
            g = get_genre_definition(genre_key)
            if g:
                ctx["active_genre"] = g
        except Exception:
            pass
    return ctx


def _format_bio_parts(bio_text: str) -> dict:
    intro = []
    bullets = []
    for raw_line in (bio_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(("- ", "* ", "• ")):
            bullets.append(line[2:].strip())
        else:
            intro.append(line)
    return {"intro": intro, "bullets": bullets}


def _resolve_people_with_courses(people_qs):
    people = list(people_qs)
    now = timezone.now()
    courses_by_ref = {}
    if people and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent

            refs = [f"person:{p.id}" for p in people]
            for ev in CalendarEvent.objects.filter(is_public=True, instructor_ref__in=refs).order_by("-start_at"):
                courses_by_ref.setdefault(ev.instructor_ref, []).append(ev)
        except Exception:
            courses_by_ref = {}
    for p in people:
        p.bio_parts = _format_bio_parts(getattr(p, "bio", ""))
        evs = courses_by_ref.get(f"person:{p.id}", [])
        p.upcoming_courses = sorted([e for e in evs if e.end_at >= now], key=lambda e: e.start_at)[:6]
        p.past_courses = [e for e in evs if e.end_at < now][:8]
    return people


def _get_event_registration_counts() -> dict[str, int]:
    counts = {}
    if not apps.is_installed("list_kit"):
        return counts
    try:
        from list_kit.models import Entry

        for e in (
            Entry.objects.filter(collection__template__slug="kurs-anmeldung")
            .exclude(status__iexact="Abgelehnt")
            .exclude(status__iexact="Abgesagt")
            .exclude(status__iexact="cancelled")
            .exclude(status__iexact="warteliste")
            .exclude(status__iexact="waitlist")
            .only("custom_data_json")
        ):
            data = e.custom_data_json if isinstance(e.custom_data_json, dict) else {}
            eid = str(data.get("event_id") or "").strip()
            if eid:
                counts[eid] = counts.get(eid, 0) + 1
    except Exception:
        pass
    return counts


def _parse_video_embed(raw_url: str) -> tuple[str, str]:
    """Return (provider_label, embed_url) for YouTube/Vimeo links, or ('', '') for direct video files."""
    import re
    u = (raw_url or "").strip()
    if not u:
        return ("", "")
    yt = re.search(r"(?:youtube\.com/(?:watch\?v=|embed/|shorts/)|youtu\.be/)([A-Za-z0-9_-]{6,20})", u)
    if yt:
        vid = yt.group(1)
        return ("YouTube", f"https://www.youtube-nocookie.com/embed/{vid}?autoplay=1")
    vm = re.search(r"vimeo\.com/(?:video/)?(\d+)", u)
    if vm:
        vid = vm.group(1)
        return ("Vimeo", f"https://player.vimeo.com/video/{vid}?autoplay=1")
    return ("", "")


def _attach_news_preview_html(entries):
    from django.utils.html import escape, linebreaks
    for e in entries:
        raw = (getattr(e, "notes", "") or "").strip()
        if not raw:
            e.preview_html = ""
        elif "<" in raw and ">" in raw:
            sanitized = _sanitize_rich_html(raw)
            sanitized = re.sub(r"</?a\b[^>]*>", "", sanitized, flags=re.IGNORECASE)
            sanitized = re.sub(r"<img\b[^>]*>", "", sanitized, flags=re.IGNORECASE)
            e.preview_html = sanitized
        else:
            e.preview_html = linebreaks(escape(raw))
    return entries


def _attach_public_entry_persons(entries):
    for e in entries:
        e.public_person = None
    pids = [int(e.person_id) for e in entries if getattr(e, "person_id", None)]
    if not pids or not apps.is_installed("domain_kit"):
        return entries
    try:
        from domain_kit.models import Person
        pmap = {p.id: p for p in Person.objects.filter(pk__in=pids, is_public=True)}
        for e in entries:
            if getattr(e, "person_id", None):
                e.public_person = pmap.get(int(e.person_id))
    except Exception:
        pass
    return entries


def _build_feed_media_styles(block: PageBlock, isz: str, image_fit: str) -> dict:
    pos = (block.image_position or "top-center").strip()
    shape = block.image_shape
    aspect = block.image_aspect
    fit_cls = "object-fit-cover" if image_fit == "cover" else "object-fit-contain bg-body-tertiary"
    shape_cls = "rounded-circle" if shape == "circle" else ("rounded-0" if shape == "square" else "rounded-3")
    aspect_css = (
        "aspect-ratio:16/9;" if aspect == "landscape"
        else ("aspect-ratio:3/4;" if aspect == "portrait"
              else ("aspect-ratio:1/1;" if (aspect == "square" or shape == "circle") else ""))
    )
    wrap_w = {"xs": "56px", "sm": "76px", "lg": "150px", "xl": "195px", "full": "100%"}.get(isz, "112px")
    side_w = {"xs": "56px", "sm": "84px", "lg": "170px", "xl": "220px", "full": "50%"}.get(isz, "128px")
    top_h = {"xs": "64px", "sm": "96px", "lg": "210px", "xl": "280px"}.get(isz, "150px")
    is_side = pos in ("middle-left", "middle-right")
    float_cls = "float-start me-3" if "left" in pos else "float-end ms-3"

    if not is_side:
        if isz == "full":
            pos_css = "height: 220px;"
        elif image_fit == "cover":
            pos_css = f"height: {top_h}; width: auto;"
        else:
            pos_css = f"max-height: {top_h}; width: auto;"
    else:
        pos_css = f"max-height: {side_w};" if isz != "full" else "max-height: 220px;"

    w100 = "w-100 " if (is_side or isz == "full") else ""
    return {
        "feed_wrap_class": f"{float_cls} mb-2 {fit_cls} {shape_cls}",
        "feed_wrap_style": f"width: {wrap_w}; max-width: 100%;{aspect_css}",
        "feed_side_box_style": f"width: {side_w};" if is_side else "",
        "feed_img_class": f"{w100}{fit_cls} {shape_cls}",
        "feed_img_style": f"max-width: 100%;{pos_css}{aspect_css}",
    }


_TEMPLATE_STD_FIELD_DEFS = [
    ("subtitle", "use_subtitle", "Untertitel", "text"),
    ("url", "use_url", "Link / URL", "url"),
    ("start_date", "use_start_date", "Datum / Beginn", "date"),
    ("end_date", "use_end_date", "Ende", "date"),
    ("location", "use_location", "Ort", "location"),
    ("category", "use_category", "Kategorie", "badge"),
    ("master_status", "use_master_status", "Status", "badge"),
    ("price", "use_price", "Preis", "currency"),
    ("amount", "use_amount", "Menge", "text"),
    ("rating", "use_rating", "Bewertung", "rating"),
    ("person", "use_person", "Person / Kontakt (öffentlich)", "person"),
    ("document", "use_document", "Dokument / Download", "document"),
]


def _get_template_field_schema(template) -> list[dict]:
    if not template:
        return []
    vis_map = template.get_field_visibility() if hasattr(template, "get_field_visibility") else {}
    is_faq = getattr(template, "content_type", "") == "faq"
    block_defaults = {"subtitle", "notes", "start_date"}
    fields = []
    seen = set()
    for key, flag, label, ftype in _TEMPLATE_STD_FIELD_DEFS:
        if getattr(template, flag, False) and key not in seen:
            fields.append({
                "key": key,
                "label": label,
                "type": ftype,
                "default_visible": True,
                "block_visible": bool(vis_map.get(key, {}).get("block", True if is_faq else (key in block_defaults))),
            })
            seen.add(key)
    for cf in (getattr(template, "custom_fields_json", None) or []):
        if not isinstance(cf, dict):
            continue
        ckey = str(cf.get("key") or "").strip()
        if not ckey:
            continue
        full_key = f"cf:{ckey}"
        if full_key in seen:
            continue
        fields.append({
            "key": full_key,
            "label": str(cf.get("label") or ckey).strip(),
            "type": str(cf.get("type") or "text").strip(),
            "default_visible": bool(cf.get("show_on_card", True)),
            "block_visible": bool(vis_map.get(full_key, {}).get("block", True if is_faq else False)),
        })
        seen.add(full_key)
    return fields


def _build_collections_field_schema_map() -> dict:
    result = {"__faq__": [], "__news__": [], "__all__": [], "__meta__": {}}
    if not apps.is_installed("list_kit"):
        return result
    try:
        from list_kit.models import Collection
        cols = list(
            Collection.objects.select_related("template")
            .filter(is_public=True)
            .exclude(template__content_type="form_inbox")
            .exclude(template__is_internal_only=True)
            .exclude(template__slug="protokoll")
        )
        union_seen = {"__faq__": set(), "__news__": set(), "__all__": set()}
        for col in cols:
            tpl = getattr(col, "template", None)
            schema = _get_template_field_schema(tpl)
            result[col.slug] = schema
            tpl_meta = None
            if tpl:
                edit_url = ""
                try:
                    edit_url = reverse("list_kit:builder_edit", args=[tpl.id])
                except Exception:
                    edit_url = ""
                tpl_meta = {"template_id": tpl.id, "template_name": tpl.name, "template_edit_url": edit_url}
                result["__meta__"][col.slug] = tpl_meta
            ctype = getattr(tpl, "content_type", "")
            buckets = ["__all__"]
            if ctype == "faq":
                buckets.append("__faq__")
                if tpl_meta and "__faq__" not in result["__meta__"]:
                    result["__meta__"]["__faq__"] = tpl_meta
            elif ctype == "news":
                buckets.append("__news__")
                if tpl_meta and "__news__" not in result["__meta__"]:
                    result["__meta__"]["__news__"] = tpl_meta
            for bkey in buckets:
                for f in schema:
                    if f["key"] not in union_seen[bkey]:
                        union_seen[bkey].add(f["key"])
                        result[bkey].append(f)
    except Exception:
        pass
    return result


def _record_block_error(data: dict, request, label: str, exc: Exception) -> None:
    """Log block exception and expose a subtle admin-only diagnostic banner."""
    logger.exception("site_kit block error in %s", label)
    user = getattr(request, "user", None) if request else None
    if user and getattr(user, "is_authenticated", False) and (
        getattr(user, "is_staff", False) or getattr(user, "is_superuser", False) or _has_site_editor_access(user)
    ):
        data["block_error"] = f"Fehler in „{label}“: {type(exc).__name__}: {str(exc)[:180]}"


def _enrich_custom_display(entry, detail_vis: dict | None = None) -> list[dict]:
    if not hasattr(entry, "get_custom_field_display"):
        return []
    out = []
    try:
        from list_kit.services import render_safe_markdown
    except Exception:
        render_safe_markdown = None
    try:
        for cf in entry.get_custom_field_display():
            if detail_vis is not None and not detail_vis.get(f"cf:{cf.get('key', '')}", True):
                continue
            item = dict(cf)
            if item.get("label"):
                item["label"] = str(item["label"]).strip().rstrip(":")
            ftype = str(item.get("type") or "").strip()
            if ftype in ("url", "page_link"):
                safe_u = _sanitize_safe_url(str(item.get("value") or ""))
                if not safe_u:
                    continue
                item["type"] = "url"
                item["value"] = safe_u
                item["is_external"] = safe_u.lower().startswith(("http://", "https://", "//"))
            elif ftype == "markdown":
                raw_md = str(item.get("value") or "").strip()
                if not raw_md:
                    continue
                item["type"] = "rich_html"
                item["html"] = render_safe_markdown(raw_md) if render_safe_markdown else _sanitize_rich_html(raw_md)
            elif ftype == "wysiwyg":
                raw_html = str(item.get("value") or "").strip()
                if not raw_html:
                    continue
                item["type"] = "rich_html"
                item["html"] = _sanitize_rich_html(raw_html)
            out.append(item)
    except Exception:
        logger.exception("site_kit _enrich_custom_display failed for entry %s", getattr(entry, "pk", None))
        return out
    return out


def _get_detail_visibility_flags(entry) -> dict:
    tpl = getattr(getattr(entry, "collection", None), "template", None)
    vis = tpl.get_field_visibility() if (tpl and hasattr(tpl, "get_field_visibility")) else {}
    return {k: bool(v.get("detail", True)) for k, v in vis.items()}


def _attach_dynamic_entry_fields(entries, cfg: dict, *, block_type: str = ""):
    entries_list = list(entries)
    if not entries_list:
        return entries_list
    hidden = set(cfg.get("hidden_fields") or [])
    shown = set(cfg.get("shown_fields") or [])
    is_opt_in = block_type in ("collection_list", "news_feed")
    is_detail = block_type == "detail"
    if "override_template_fields" in cfg:
        has_override = bool(cfg.get("override_template_fields"))
    else:
        has_override = bool(shown or hidden)

    if block_type == "faq_list":
        entries_list = _attach_public_entry_persons(entries_list)

    doc_map = {}
    if not is_detail and apps.is_installed("domain_kit"):
        doc_ids = {
            getattr(e, "linked_document_id", None)
            for e in entries_list
            if getattr(e, "linked_document_id", None)
        }
        if doc_ids:
            try:
                from domain_kit.models import Document
                for doc in Document.objects.filter(id__in=doc_ids, is_public=True):
                    if getattr(doc, "file", None):
                        doc_map[doc.id] = {"title": doc.title or "Dokument", "url": doc.file.url}
            except Exception:
                logger.exception("site_kit handled exception")

    for entry in entries_list:
        tpl = getattr(getattr(entry, "collection", None), "template", None)
        tpl_vis = tpl.get_field_visibility() if (tpl and hasattr(tpl, "get_field_visibility")) else {}
        fields = []

        def _want(field_key: str) -> bool:
            if is_detail:
                if field_key in ("url", "document", "start_date", "subtitle", "person", "notes"):
                    return False
                return bool(tpl_vis.get(field_key, {}).get("detail", True))
            if has_override:
                if is_opt_in:
                    if field_key in ("subtitle", "start_date", "notes"):
                        return field_key not in hidden
                    return field_key in shown
                return field_key not in hidden
            if field_key in tpl_vis:
                return bool(tpl_vis[field_key].get("block", False))
            if is_opt_in:
                return field_key in ("subtitle", "start_date", "notes")
            return True

        if block_type in ("collection_list", "news_feed"):
            entry.display_subtitle = entry.resolved_subtitle if _want("subtitle") else ""
            entry.show_date_in_card = _want("start_date")
            if not _want("start_date") and hasattr(entry, "display_date"):
                entry.display_date = ""
            if not _want("notes"):
                entry.short_text = ""
                if hasattr(entry, "preview_html"):
                    entry.preview_html = ""
        elif block_type == "faq_list":
            entry.faq_show_subtitle = bool(
                getattr(tpl, "use_subtitle", False)
                and _want("subtitle")
                and (getattr(entry, "subtitle", "") or "").strip()
            )
            entry.faq_show_notes = _want("notes")
            if entry.faq_show_notes and getattr(tpl, "use_rich_notes", False) and (getattr(entry, "notes", "") or "").strip():
                entry.faq_body_html = _sanitize_rich_html(entry.notes)
            else:
                entry.faq_body_html = ""

        # Built-in URL
        if getattr(tpl, "use_url", False) and _want("url") and (getattr(entry, "url", "") or "").strip():
            safe_url = _sanitize_safe_url(entry.url)
            if safe_url:
                tpl_ui = tpl.get_ui_style() if (tpl and hasattr(tpl, "get_ui_style")) else {}
                tpl_url_lbl = (tpl_ui.get("default_url_label") or "").strip() if isinstance(tpl_ui, dict) else ""
                block_url_lbl = (cfg.get("default_url_label") or "").strip()
                fields.append({
                    "key": "url",
                    "label": (getattr(entry, "url_label", "") or "").strip() or block_url_lbl or tpl_url_lbl or "Mehr erfahren",
                    "type": "url",
                    "value": safe_url,
                    "is_external": safe_url.lower().startswith(("http://", "https://", "//")),
                    "is_primary_url": True,
                })

        # Dates (for FAQ show start_date; for all show end_date if set)
        if block_type == "faq_list" and getattr(tpl, "use_start_date", False) and _want("start_date") and getattr(entry, "start_date", None):
            fields.append({
                "key": "start_date",
                "label": "Datum",
                "type": "date",
                "value": timezone.localtime(entry.start_date).strftime("%d.%m.%Y"),
            })
        if getattr(tpl, "use_end_date", False) and _want("end_date") and getattr(entry, "end_date", None):
            fields.append({
                "key": "end_date",
                "label": "Bis",
                "type": "date",
                "value": timezone.localtime(entry.end_date).strftime("%d.%m.%Y"),
            })
        if getattr(tpl, "use_location", False) and _want("location") and (getattr(entry, "location", "") or "").strip():
            fields.append({
                "key": "location",
                "label": "Ort",
                "type": "location",
                "value": entry.location.strip(),
            })
        if getattr(tpl, "use_category", False) and _want("category") and (getattr(entry, "category_label", "") or "").strip():
            fields.append({
                "key": "category",
                "label": "Kategorie",
                "type": "badge",
                "value": entry.category_label.strip(),
            })
        if getattr(tpl, "use_master_status", False) and _want("master_status") and (getattr(entry, "master_status_label", "") or "").strip():
            fields.append({
                "key": "master_status",
                "label": "Status",
                "type": "badge",
                "value": entry.master_status_label.strip(),
            })
        if getattr(tpl, "use_price", False) and _want("price") and getattr(entry, "price", None) is not None:
            fields.append({
                "key": "price",
                "label": "Preis",
                "type": "currency",
                "value": f"{entry.price:.2f} €".replace(".", ","),
            })
        if getattr(tpl, "use_amount", False) and _want("amount") and getattr(entry, "amount_value", None) is not None:
            unit = (getattr(entry, "amount_unit", "") or "").strip()
            val_str = f"{entry.amount_value:g}" + (f" {unit}" if unit else "")
            fields.append({
                "key": "amount",
                "label": "Menge",
                "type": "text",
                "value": val_str,
            })
        if getattr(tpl, "use_rating", False) and _want("rating") and getattr(entry, "rating", None):
            try:
                stars = max(1, min(5, int(entry.rating)))
                fields.append({
                    "key": "rating",
                    "label": "Bewertung",
                    "type": "rating",
                    "value": stars,
                })
            except (TypeError, ValueError):
                pass
        if block_type == "faq_list" and getattr(tpl, "use_person", False) and _want("person") and getattr(entry, "public_person", None):
            pub_p = entry.public_person
            fields.append({
                "key": "person",
                "label": "Kontakt",
                "type": "person",
                "value": pub_p.full_name,
                "url": reverse("site_kit:person_detail", args=[pub_p.id]),
            })
        if getattr(tpl, "use_document", False) and _want("document"):
            ld_id = getattr(entry, "linked_document_id", None)
            if ld_id and ld_id in doc_map:
                fields.append({
                    "key": "document",
                    "label": doc_map[ld_id]["title"],
                    "type": "document",
                    "value": doc_map[ld_id]["url"],
                })

        # Dynamic custom fields from ListTemplate.custom_fields_json (detail views render custom_display separately)
        if not is_detail and hasattr(entry, "get_custom_field_display"):
            try:
                for cf in entry.get_custom_field_display():
                    cf_key = f"cf:{cf['key']}"
                    if not _want(cf_key):
                        continue
                    ftype = str(cf.get("type") or "text").strip()
                    val = cf.get("value")
                    if ftype in ("url", "page_link"):
                        safe_u = _sanitize_safe_url(str(val or ""))
                        if not safe_u:
                            continue
                        fields.append({
                            "key": cf_key,
                            "label": cf.get("label") or cf["key"],
                            "type": "url",
                            "value": safe_u,
                            "is_external": safe_u.lower().startswith(("http://", "https://", "//")),
                            "is_primary_url": False,
                        })
                    elif ftype == "email":
                        em = str(val or "").strip()
                        if em:
                            fields.append({
                                "key": cf_key,
                                "label": cf.get("label") or cf["key"],
                                "type": "email",
                                "value": em,
                            })
                    elif ftype == "checkbox":
                        fields.append({
                            "key": cf_key,
                            "label": str(cf.get("label") or cf["key"]).strip().rstrip(":"),
                            "type": "badge",
                            "value": str(cf.get("label") or str(val)).strip().rstrip(":"),
                        })
                    elif ftype == "markdown":
                        raw_md = str(val or "").strip()
                        if raw_md:
                            try:
                                from list_kit.services import render_safe_markdown as _rsm
                                md_html = _rsm(raw_md)
                            except Exception:
                                md_html = _sanitize_rich_html(raw_md)
                            fields.append({
                                "key": cf_key,
                                "label": str(cf.get("label") or cf["key"]).strip().rstrip(":"),
                                "type": "rich_html",
                                "value": raw_md,
                                "html": md_html,
                            })
                    elif ftype == "wysiwyg":
                        raw_html = str(val or "").strip()
                        if raw_html:
                            fields.append({
                                "key": cf_key,
                                "label": str(cf.get("label") or cf["key"]).strip().rstrip(":"),
                                "type": "rich_html",
                                "value": raw_html,
                                "html": _sanitize_rich_html(raw_html),
                            })
                    else:
                        fields.append({
                            "key": cf_key,
                            "label": str(cf.get("label") or cf["key"]).strip().rstrip(":"),
                            "type": ftype,
                            "value": str(val),
                        })
            except Exception:
                logger.exception("site_kit handled exception")

        entry.dynamic_fields = fields
        entry.dynamic_links = [f for f in fields if f.get("type") == "url"]
        entry.dynamic_meta_fields = [f for f in fields if f.get("type") != "url"]
    return entries_list


def _resolve_block_data(block: PageBlock, request=None) -> dict:
    cfg = block.config_json if isinstance(block.config_json, dict) else {}
    limit = int(cfg.get("limit") or 6)
    data = {
        "block": block,
        "config": cfg,
        "anchor": block.resolved_anchor,
        "image_size": block.image_size,
        "image_wrap": bool(cfg.get("image_wrap", False)),
        "full_footer": bool(cfg.get("full_footer", False)),
        "header_style": (SiteConfig.get_solo().block_header_style or "clean"),
    }

    if block.block_type == "news_feed" and apps.is_installed("list_kit"):
        try:
            from django.utils.html import strip_tags
            from list_kit.services import get_published_entries
            col_slug = (cfg.get("collection_slug") or "").strip() or None
            news_sort = (cfg.get("collection_sort") or "").strip() or None
            n_items = _attach_public_entry_persons(_attach_news_preview_html(
                get_published_entries(content_type="news", collection_slug=col_slug, limit=limit, sort_by=news_sort)
            ))
            for ne in n_items:
                ne.short_text = " ".join(strip_tags(getattr(ne, "preview_html", "") or getattr(ne, "notes", "") or "").split())
            data["news_items"] = _attach_dynamic_entry_fields(n_items, cfg, block_type="news_feed")
        except Exception as exc:
            _record_block_error(data, request, f"news_feed #{block.id}", exc)
            data["news_items"] = []
        data["field_link_style"] = "link" if cfg.get("field_link_style") == "link" else "button"
        data["detail_link_label"] = (cfg.get("detail_link_label") or "").strip() or "Details ansehen"
        data["news_layout"] = cfg.get("news_layout") or "grid"
        co = (cfg.get("card_order") or "").strip()
        data["card_order"] = co if co in ("image_top", "title_top", "image_left", "image_right", "no_image") else ""
        nis = (cfg.get("news_image_source") or "cover_only").strip()
        data["news_image_source"] = nis if nis in ("cover_only", "cover_or_gallery") else "cover_only"
        nd = (cfg.get("news_density") or "").strip()
        if nd not in ("full", "compact", "single_line"):
            nd = "compact" if block.is_compact else "full"
        data["news_density"] = nd
        data["show_news_images"] = False if data["card_order"] == "no_image" else cfg.get("show_news_images", True)
        data["show_entry_person"] = bool(cfg.get("show_entry_person", False))
        data["full_footer"] = cfg.get("full_footer", True)
        nif = (cfg.get("news_image_fit") or "contain").strip()
        data["news_image_fit"] = nif if nif in ("contain", "cover") else "contain"
        data.update(_build_feed_media_styles(block, data["image_size"], data["news_image_fit"]))

    elif block.block_type == "collection_list" and apps.is_installed("list_kit"):
        try:
            from django.utils.html import strip_tags
            from list_kit.models import Collection
            col_slug = (cfg.get("collection_slug") or "").strip()
            col_obj = None
            if col_slug:
                col_obj = (
                    Collection.objects.select_related("template")
                    .filter(slug=col_slug, is_public=True)
                    .exclude(template__content_type="form_inbox")
                    .exclude(template__is_internal_only=True)
                    .exclude(template__slug="protokoll")
                    .first()
                )
            data["list_collection"] = col_obj
            if col_obj is not None:
                from django.db.models import Q as _Q
                entries_qs = (
                    col_obj.entries.exclude(visibility__in=("private", "draft", "restricted", "internal", "archived"))
                    .select_related("collection", "collection__template", "cover_media_asset")
                    .prefetch_related("images__media_asset")
                )
                ccat = (cfg.get("collection_category") or "").strip()
                if ccat:
                    if ccat.isdigit():
                        entries_qs = entries_qs.filter(category_id=int(ccat))
                    else:
                        entries_qs = entries_qs.filter(_Q(category_label__iexact=ccat))
                csort = (cfg.get("collection_sort") or "position").strip()
                csort_map = {
                    "position": ("-is_pinned", "position", "-created_at"),
                    "title": ("-is_pinned", "title", "-created_at"),
                    "created_desc": ("-is_pinned", "-created_at"),
                    "created_asc": ("-is_pinned", "created_at"),
                    "status": ("-is_pinned", "status", "position", "-created_at"),
                }
                entries = list(entries_qs.order_by(*csort_map.get(csort, csort_map["position"]))[:limit])
                entries = _attach_public_entry_persons(_attach_news_preview_html(entries))
                col_tpl = getattr(col_obj, "template", None)
                col_ui = col_tpl.get_ui_style() if col_tpl else {}
                use_start_dt = bool(getattr(col_tpl, "use_start_date", False))
                show_created_dt = bool(col_ui.get("show_date", False))
                for ne in entries:
                    ne.short_text = " ".join(strip_tags(getattr(ne, "preview_html", "") or getattr(ne, "notes", "") or "").split())
                    if use_start_dt and getattr(ne, "start_date", None):
                        ne.display_date = timezone.localtime(ne.start_date).strftime("%d.%m.%Y")
                    elif show_created_dt and getattr(ne, "created_at", None):
                        ne.display_date = timezone.localtime(ne.created_at).strftime("%d.%m.%Y")
                    else:
                        ne.display_date = ""
                data["list_items"] = _attach_dynamic_entry_fields(entries, cfg, block_type="collection_list")
            else:
                data["list_items"] = []
        except Exception as exc:
            _record_block_error(data, request, f"collection_list #{block.id}", exc)
            data["list_collection"] = None
            data["list_items"] = []
        data["field_link_style"] = "link" if cfg.get("field_link_style") == "link" else "button"
        data["detail_link_label"] = (cfg.get("detail_link_label") or "").strip() or "Details ansehen"
        data["news_layout"] = cfg.get("news_layout") or "grid"
        co_c = (cfg.get("card_order") or "").strip()
        data["card_order"] = co_c if co_c in ("image_top", "title_top", "image_left", "image_right", "no_image") else ""
        nis_c = (cfg.get("news_image_source") or "cover_only").strip()
        data["news_image_source"] = nis_c if nis_c in ("cover_only", "cover_or_gallery") else "cover_only"
        nd = (cfg.get("news_density") or "").strip()
        if nd not in ("full", "compact", "single_line"):
            nd = "compact" if block.is_compact else "full"
        data["news_density"] = nd
        data["show_news_images"] = cfg.get("show_news_images", True)
        data["show_entry_person"] = bool(cfg.get("show_entry_person", False))
        data["full_footer"] = cfg.get("full_footer", True)
        nif = (cfg.get("news_image_fit") or "contain").strip()
        data["news_image_fit"] = nif if nif in ("contain", "cover") else "contain"
        data.update(_build_feed_media_styles(block, data["image_size"], data["news_image_fit"]))
        custom_heading = (block.title or "").strip()
        show_col_title = bool(cfg.get("show_collection_title", False))
        col_obj_res = data.get("list_collection")
        data["collection_heading"] = custom_heading or (col_obj_res.title if (col_obj_res and show_col_title) else "")

    elif block.block_type == "faq_list" and apps.is_installed("list_kit"):
        faq_sort = (cfg.get("faq_sort") or "position").strip()
        if faq_sort not in ("position", "created_desc", "created_asc", "title"):
            faq_sort = "position"
        try:
            from list_kit.services import get_published_entries
            col_slug = (cfg.get("collection_slug") or "").strip() or None
            faq_entries = get_published_entries(content_type="faq", collection_slug=col_slug, limit=limit, sort_by=faq_sort)
            data["faq_items"] = _attach_dynamic_entry_fields(faq_entries, cfg, block_type="faq_list")
        except Exception as exc:
            _record_block_error(data, request, f"faq_list #{block.id}", exc)
            data["faq_items"] = []
        data["field_link_style"] = "link" if cfg.get("field_link_style") == "link" else "button"
        data["detail_link_label"] = (cfg.get("detail_link_label") or "").strip() or "Details ansehen"
        data["faq_first_open"] = (cfg.get("faq_initial_state") or "first_open").strip() != "all_closed"

    elif block.block_type == "public_form" and apps.is_installed("list_kit"):
        try:
            from list_kit.models import Collection
            col_slug = (cfg.get("collection_slug") or "").strip()
            qs = Collection.objects.select_related("template").filter(is_public=True, allow_public_submit=True)
            col = qs.filter(slug=col_slug).first() if col_slug else qs.filter(template__content_type="form_inbox").first()
            data["form_collection"] = col
        except Exception:
            data["form_collection"] = None

    elif block.block_type == "upcoming_events" and apps.is_installed("cal_kit"):
        if cfg.get("full_list") or getattr(block.page, "slug", "") == "termine":
            ev_data = _build_events_list_data(request)
            data["full_list"] = True
            data["site_cfg"] = SiteConfig.get_solo()
            data.update(ev_data)
        else:
            show_highlights = bool(cfg.get("show_highlights", True))
            show_category_badge = bool(cfg.get("show_category_badge", True))
            data["show_highlights"] = show_highlights
            data["show_category_badge"] = show_category_badge
            try:
                from cal_kit.models import CalendarEvent
                now = timezone.now()
                qs = CalendarEvent.objects.select_related("category").filter(is_public=True, end_at__gte=now)
                cal_cat = (cfg.get("calendar_category") or "").strip()
                if cal_cat.isdigit():
                    qs = qs.filter(category_id=int(cal_cat))
                    data["calendar_category_id"] = cal_cat
                order_fields = ("-is_featured", "start_at") if show_highlights else ("start_at",)
                ev_list = list(qs.order_by(*order_fields)[: max(1, min(100, limit))])
                for ev in ev_list:
                    cs = ev.color_state or (ev.category.color_state if ev.category_id and ev.category else 1)
                    ev.resolved_color_css = f"var(--theme-state-{cs}, var(--app-primary, #0d6efd))"
                    raw_ev_icon = (ev.icon or "").strip()
                    if raw_ev_icon == "none":
                        ev.resolved_icon = ""
                    else:
                        ev.resolved_icon = raw_ev_icon or ((ev.category.icon if ev.category_id and ev.category else "") or "").strip()
                data["events"] = ev_list
            except Exception as exc:
                _record_block_error(data, request, f"upcoming_events #{block.id}", exc)
                data["events"] = []

    elif block.block_type in ("hero", "text_image", "rich_html"):
        raw_pos = (cfg.get("image_position") or "middle-right").strip()
        pos_norm = {
            "left": "middle-left",
            "right": "middle-right",
            "top": "top-center",
            "bottom": "bottom-center",
        }.get(raw_pos, raw_pos)
        data["image_pos_norm"] = pos_norm

    elif block.block_type == "people_grid" and apps.is_installed("domain_kit"):
        try:
            from django.db.models import Q
            from domain_kit.models import Person

            qs = Person.objects.filter(is_public=True).prefetch_related("roles")
            role_filters = block.role_filters
            if role_filters:
                q_role = Q()
                for rf in role_filters:
                    q_role |= Q(roles__name__icontains=rf)
                qs = qs.filter(q_role).distinct()
            cat_filters = block.category_filters
            if cat_filters:
                q_cat = Q()
                for cf in cat_filters:
                    q_cat |= Q(category__name__icontains=cf)
                qs = qs.filter(q_cat).distinct()
            p_order = (cfg.get("people_order") or "last_name").strip()
            if p_order == "first_name":
                people_list = list(qs.order_by("first_name", "last_name", "id")[:limit])
            elif p_order == "newest":
                people_list = list(qs.order_by("-id")[:limit])
            elif p_order == "oldest":
                people_list = list(qs.order_by("id")[:limit])
            elif p_order == "random":
                import random
                people_list = list(qs)
                random.shuffle(people_list)
                people_list = people_list[:limit]
            else:
                people_list = list(qs.order_by("last_name", "first_name", "id")[:limit])
            if apps.is_installed("auth_kit") and people_list:
                try:
                    from auth_kit.models import UserProfile

                    priv_by_uid = {
                        up.user_id: up
                        for up in UserProfile.objects.filter(privacy_configured_at__isnull=False)
                    }
                    filtered_people = []
                    for p in people_list:
                        up = priv_by_uid.get(getattr(p, "user_id", None))
                        if up is not None:
                            if not up.privacy_public_profile:
                                continue
                            if not up.privacy_public_photos:
                                p.photo = None
                        filtered_people.append(p)
                    people_list = filtered_people
                except Exception:
                    pass
            data["people"] = _resolve_people_with_courses(people_list)
        except Exception as exc:
            _record_block_error(data, request, f"people_grid #{block.id}", exc)
            data["people"] = []
        data["show_photos"] = cfg.get("show_photos", True)
        data["show_job_title"] = cfg.get("show_job_title", True)
        data["show_email"] = cfg.get("show_email", True)
        data["person_col_span"] = int(cfg.get("person_col_span") or 4)
        pcs = cfg.get("person_card_style") or "card"
        data["person_card_style"] = pcs
        data["people_layout"] = cfg.get("people_layout") or "grid"
        raw_pos = (cfg.get("image_position") or "").strip()
        if not raw_pos or raw_pos in ("right", "left", "top", "bottom"):
            if pcs == "horizontal":
                raw_pos = "middle-right" if raw_pos == "right" else "middle-left"
            else:
                raw_pos = {"left": "middle-left", "right": "top-center", "top": "top-center", "bottom": "bottom-center"}.get(raw_pos, "top-center")
        data["person_image_position"] = raw_pos
        data["image_size"] = block.image_size
        data["image_wrap"] = bool(cfg.get("image_wrap"))
        data["full_footer"] = bool(cfg.get("full_footer"))

    elif block.block_type == "downloads" and apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Document
            qs = Document.objects.filter(is_public=True).select_related("category")
            sel_ids = [int(x) for x in (cfg.get("selected_doc_ids") or []) if str(x).isdigit()]
            if sel_ids:
                doc_map_by_id = {d.id: d for d in qs.filter(id__in=sel_ids)}
                docs_list = [doc_map_by_id[i] for i in sel_ids if i in doc_map_by_id]
            else:
                d_cat = (cfg.get("doc_category") or "").strip()
                if d_cat.isdigit():
                    qs = qs.filter(category_id=int(d_cat))
                d_topic = (cfg.get("doc_topic") or "").strip()
                if d_topic:
                    qs = qs.filter(topic=d_topic)
                d_sort = (cfg.get("doc_sort") or "newest").strip()
                if d_sort == "title":
                    qs = qs.order_by("title", "id")
                elif d_sort == "doc_date":
                    qs = qs.order_by("-document_date", "-created_at", "-id")
                else:
                    qs = qs.order_by("-created_at", "-id")
                docs_list = list(qs[:limit])
            for d in docs_list:
                fname = (d.file_name or (d.file.name.rsplit("/", 1)[-1] if d.file else "") or "").lower()
                ext = fname.rsplit(".", 1)[-1] if "." in fname else ""
                if ext == "pdf":
                    d.file_icon = "bi-file-earmark-pdf text-danger"
                elif ext in ("doc", "docx", "odt", "rtf"):
                    d.file_icon = "bi-file-earmark-word text-primary"
                elif ext in ("xls", "xlsx", "ods", "csv"):
                    d.file_icon = "bi-file-earmark-excel text-success"
                elif ext in ("png", "jpg", "jpeg", "gif", "webp", "svg"):
                    d.file_icon = "bi-file-earmark-image text-info"
                elif ext in ("md", "markdown"):
                    d.file_icon = "bi-file-earmark-richtext text-primary"
                else:
                    d.file_icon = "bi-file-earmark-text text-secondary"
                d.resolved_filename = d.file_name or (d.file.name.rsplit("/", 1)[-1] if d.file else d.title)
                d.can_preview = bool(d.file or d.extracted_text)
            data["documents"] = docs_list
        except Exception as exc:
            _record_block_error(data, request, f"downloads #{block.id}", exc)
            data["documents"] = []
        d_lay = (cfg.get("doc_layout") or "list").strip()
        data["doc_layout"] = d_lay if d_lay in ("list", "cards") else "list"
        data["doc_show_preview"] = cfg.get("doc_show_preview", True)
        data["doc_show_meta"] = cfg.get("doc_show_meta", True)

    elif block.block_type == "program_hub":
        data.update(_build_program_hub_data())

    elif block.block_type == "shop_catalog" and apps.is_installed("commerce_kit"):
        try:
            from commerce_kit.cart import get_cart_summary
            from commerce_kit.models import CommerceSettings, Product, ProductCategory
            scfg = CommerceSettings.get_solo()
            fixed_cat = (cfg.get("category_slug") or "").strip()
            exclude_cat = (cfg.get("exclude_category_slug") or "").strip()
            url_cat = (request.GET.get("shop_kat") or "").strip() if request else ""
            if fixed_cat:
                cat_slug = fixed_cat
            elif url_cat and url_cat != exclude_cat:
                cat_slug = url_cat
            else:
                cat_slug = ""
            is_staff_user = bool(request and getattr(request, "user", None) and request.user.is_authenticated and request.user.is_staff)
            staff_shop_mode = bool(is_staff_user and request.session.get("site_shop_staff_mode"))
            base_qs = Product.objects.filter(is_active=True).select_related("category")
            if not staff_shop_mode:
                base_qs = base_qs.filter(is_public=True)
            if apps.is_installed("apps.moodsticks"):
                base_qs = base_qs.select_related("mood_profile").prefetch_related("mood_relations__mood")
            if exclude_cat:
                base_qs = base_qs.exclude(category__slug=exclude_cat)
            if fixed_cat:
                base_qs = base_qs.filter(category__slug=fixed_cat)
            try:
                lim = int(cfg.get("limit") or 0)
            except (TypeError, ValueError):
                lim = 0
            client_filter = (lim == 0 and not fixed_cat)
            qs = base_qs
            if cat_slug and not client_filter:
                qs = qs.filter(category__slug=cat_slug)
            if lim > 0:
                qs = qs[:lim]
            cat_qs = ProductCategory.objects.filter(products__in=base_qs).distinct()
            if fixed_cat:
                cat_qs = cat_qs.filter(slug=fixed_cat)
            elif exclude_cat:
                cat_qs = cat_qs.exclude(slug=exclude_cat)
            if request is not None:
                show_drawer = not getattr(request, "_ds_cart_drawer_rendered", False)
                request._ds_cart_drawer_rendered = True
                show_staff_bar = is_staff_user and not getattr(request, "_ds_shop_staff_bar_rendered", False)
                if show_staff_bar:
                    request._ds_shop_staff_bar_rendered = True
            else:
                show_drawer = True
                show_staff_bar = False
            products_list = list(qs)
            data["shop_cfg"] = scfg
            data["shop_products"] = products_list
            _enrich_moodsticks_shop_data(data, products_list)
            data["shop_categories"] = list(cat_qs)
            data["shop_active_cat"] = "" if fixed_cat else cat_slug
            data["shop_cart"] = get_cart_summary(request) if request else None
            data["shop_show_filters"] = bool(cfg.get("show_filters", not fixed_cat))
            data["shop_show_cart_btn"] = bool(cfg.get("show_cart_btn", show_drawer))
            data["shop_show_mood_finder_btn"] = bool(cfg.get("show_mood_finder_btn", False))
            data["shop_all_label"] = (cfg.get("all_label") or "Alle").strip()[:40]
            data["shop_show_cart_drawer"] = show_drawer
            data["shop_is_staff"] = is_staff_user
            data["shop_staff_mode"] = staff_shop_mode
            data["shop_show_staff_bar"] = show_staff_bar
            data["shop_section_anchor"] = (cfg.get("anchor") or block.resolved_anchor or "").strip()
            data["shop_client_filter"] = client_filter
        except Exception as exc:
            _record_block_error(data, request, f"shop_catalog #{block.id}", exc)
            data["shop_products"] = []
            data["shop_categories"] = []

    elif block.block_type == "mood_finder" and apps.is_installed("apps.moodsticks"):
        try:
            from apps.moodsticks.models import Mood
            data["mood_finder_moods"] = list(Mood.objects.all())
            data["mood_finder_anchor"] = (cfg.get("anchor") or "stimmungs-finder").strip()
            data["mood_finder_disclaimer"] = (cfg.get("disclaimer") or "").strip()
        except Exception as exc:
            _record_block_error(data, request, f"mood_finder #{block.id}", exc)
            data["mood_finder_moods"] = []

    elif block.block_type == "community_feed" and apps.is_installed("community_kit"):
        try:
            from community_kit.models import CommunityPost, CommunitySettings
            try:
                lim = max(1, min(24, int(cfg.get("limit") or 6)))
            except (TypeError, ValueError):
                lim = 6
            data["community_cfg"] = CommunitySettings.get_solo()
            data["community_posts"] = list(
                CommunityPost.objects.filter(is_published=True)
                .select_related("author")
                .prefetch_related("comments")[:lim]
            )
        except Exception as exc:
            _record_block_error(data, request, f"community_feed #{block.id}", exc)
            data["community_posts"] = []

    elif block.block_type == "quick_links":
        data["quick_links"] = cfg.get("links") if isinstance(cfg.get("links"), list) else []
        ll = (cfg.get("links_layout") or "grid_3").strip()
        data["links_layout"] = ll if ll in ("stack", "inline", "grid_2", "grid_3", "grid_4") else "grid_3"
        ls = (cfg.get("links_style") or "cards").strip()
        data["links_style"] = ls if ls in ("cards", "pills", "minimal") else "cards"
        data["show_icons"] = cfg.get("show_icons", True)

    elif block.block_type == "annual_program":
        p_slug = (cfg.get("program_slug") or "").strip() or None
        if not p_slug and getattr(block.page, "slug", "").startswith("programm-"):
            p_slug = block.page.slug[len("programm-"):]
        yr = ((request.GET.get("jahr") or "").strip() if request else "") or str(cfg.get("program_year") or "").strip()
        cid = ((request.GET.get("kategorie") or "").strip() if request else "") or str(cfg.get("calendar_category") or "").strip()
        iref = (request.GET.get("dozent") or "").strip() if request else None
        raw_plan = (request.GET.get("planung") or "").strip() if request else ""
        inc_unsched = True if raw_plan == "1" else (False if raw_plan == "0" else None)
        allow_draft = bool(request and getattr(request, "user", None) and request.user.is_authenticated and _has_site_editor_access(request.user))
        prog = _build_program_data(
            year=yr or None,
            cat_id=cid or None,
            instructor_ref=iref or None,
            program_slug=p_slug,
            include_unscheduled=inc_unsched,
            allow_draft=allow_draft,
        )
        items_list = prog["items"]
        try:
            lim = int(cfg.get("limit") or 0)
        except (TypeError, ValueError):
            lim = 0
        has_more = bool(lim > 0 and len(items_list) > lim)
        if lim > 0:
            items_list = items_list[:lim]
        pl = (cfg.get("program_layout") or "cards").strip()
        is_prog_page = bool(request and getattr(block.page, "slug", "").startswith("programm"))
        data["program_items"] = items_list
        data["program_recap"] = prog.get("program_recap")
        data["program_year"] = prog["year"]
        data["program_title"] = prog["program_title"]
        data["program_title_has_year"] = prog.get("program_title_has_year", False)
        data["program_obj"] = prog.get("program_obj")
        data["program_description"] = prog.get("program_description", "")
        data["program_status"] = prog.get("program_status", "published")
        data["unscheduled_count"] = prog.get("unscheduled_count", 0)
        data["include_unscheduled"] = prog.get("include_unscheduled", False)
        data["program_slug"] = (p_slug if p_slug != "__all__" else "") or ""
        data["program_layout"] = pl if pl in ("cards", "compact", "carousel") else "cards"
        data["program_has_more"] = has_more or (lim > 0)
        eff_print = _get_program_print_config(SiteConfig.get_solo(), program_slug=data["program_slug"])
        data["program_print_cfg"] = eff_print
        data["program_has_terms"] = bool(
            eff_print.get("terms_general")
            or eff_print.get("terms_registration")
            or eff_print.get("terms_contacts")
            or eff_print.get("terms_bank")
        )
        data["program_show_terms_online"] = bool(eff_print.get("show_terms_online", True) and data["program_has_terms"])
        data["program_auto_contacts"] = _collect_program_contacts(prog["items"])
        data["show_pdf_button"] = cfg.get("show_pdf_button", True)
        show_filters = cfg.get("show_filters", is_prog_page)
        if show_filters:
            data["program_years"] = prog["years"]
            data["program_categories"] = prog["categories"]
            data["active_category"] = cid or ""

    elif block.block_type == "photo_gallery":
        col_slug = (cfg.get("collection_slug") or "").strip() or None
        photos = []
        if apps.is_installed("list_kit"):
            try:
                from list_kit.services import get_gallery_photos
                photos = get_gallery_photos(collection_slug=col_slug, limit=int(cfg.get("limit") or 60))
            except Exception:
                photos = []
        linked_event = None
        ev_id = str(cfg.get("linked_event_id") or "").strip()
        if ev_id.isdigit() and apps.is_installed("cal_kit"):
            try:
                from cal_kit.models import CalendarEvent
                linked_event = CalendarEvent.objects.filter(pk=int(ev_id), is_public=True).first()
            except Exception:
                linked_event = None
        linked_person = None
        pid = str(cfg.get("linked_person_id") or "").strip()
        if pid.isdigit() and apps.is_installed("domain_kit"):
            try:
                from domain_kit.models import Person
                linked_person = Person.objects.filter(pk=int(pid), is_public=True).first()
            except Exception:
                linked_person = None
        data["gallery_photos"] = photos
        data["gallery_layout"] = cfg.get("gallery_layout") if cfg.get("gallery_layout") in ("grid", "carousel") else "grid"
        data["gallery_cols"] = int(cfg.get("gallery_cols") or 3)
        raw_iv = cfg.get("gallery_interval")
        data["gallery_interval"] = int(raw_iv) if str(raw_iv).isdigit() and int(raw_iv) in (0, 3000, 5000, 8000) else 0
        cm = cfg.get("gallery_caption_mode")
        data["gallery_caption_mode"] = cm if cm in ("below", "overlay", "none") else "below"
        data["gallery_show_thumbs"] = cfg.get("gallery_show_thumbs", True) is not False and str(cfg.get("gallery_show_thumbs", "1")) != "0"
        raw_gh = cfg.get("gallery_height")
        data["gallery_height"] = int(raw_gh) if str(raw_gh).isdigit() and int(raw_gh) in (300, 440, 580) else 440
        data["linked_event"] = linked_event
        data["linked_person"] = linked_person

    elif block.block_type == "artwork_gallery":
        artworks = []
        artists = []
        if apps.is_installed("list_kit"):
            try:
                from list_kit.models import Entry as ListEntry
                limit = max(1, min(120, int(cfg.get("limit") or 48)))
                qs = (
                    ListEntry.objects.filter(
                        collection__template__slug="meine-werke-tpl",
                        visibility="public",
                    )
                    .select_related("collection__owner", "cover_media_asset")
                    .prefetch_related("images")
                    .order_by("-is_pinned", "position", "-created_at")
                )
                filter_pid = str(cfg.get("linked_person_id") or "").strip()
                if filter_pid.isdigit() and apps.is_installed("domain_kit"):
                    try:
                        from domain_kit.models import Person
                        from django.contrib.auth import get_user_model
                        fp = Person.objects.filter(pk=int(filter_pid), is_public=True).first()
                        target_uid = getattr(fp, "user_id", None) if fp else None
                        if not target_uid and fp and fp.email:
                            u_match = get_user_model().objects.filter(email=fp.email).first()
                            target_uid = u_match.id if u_match else None
                        if target_uid:
                            qs = qs.filter(collection__slug=f"meine-werke-{target_uid}")
                        else:
                            qs = qs.none()
                    except Exception:
                        pass
                qs = qs[:limit]
                person_by_uid = {}
                person_by_email = {}
                if apps.is_installed("domain_kit"):
                    try:
                        from domain_kit.models import Person
                        for p in Person.objects.filter(is_public=True):
                            if getattr(p, "user_id", None):
                                person_by_uid[p.user_id] = p
                            if p.email:
                                person_by_email[p.email.lower()] = p
                    except Exception:
                        pass
                seen_artists = {}
                privacy_by_uid = {}
                if apps.is_installed("auth_kit"):
                    try:
                        from auth_kit.models import UserProfile
                        for up in UserProfile.objects.filter(privacy_configured_at__isnull=False):
                            privacy_by_uid[up.user_id] = up
                    except Exception:
                        pass
                hidden_by_privacy = 0
                for e in qs:
                    owner = getattr(e.collection, "owner", None)
                    if owner and owner.id in privacy_by_uid:
                        if not getattr(privacy_by_uid[owner.id], "privacy_public_artworks", True):
                            hidden_by_privacy += 1
                            continue
                    try:
                        artist_person = None
                        if owner:
                            artist_person = person_by_uid.get(owner.id)
                            if not artist_person and owner.email:
                                artist_person = person_by_email.get(owner.email.lower())
                        artist_name = (
                            artist_person.full_name
                            if artist_person
                            else (owner.get_full_name() or owner.username if owner else "")
                        )
                        img_url = ""
                        full_img_url = ""
                        if e.cover_media_asset_id and e.cover_media_asset:
                            img_url = e.cover_media_asset.get_variant("md").get("url") or e.cover_media_asset.url
                            full_img_url = e.cover_media_asset.url or img_url
                        elif e.cover_image:
                            try:
                                img_url = e.cover_image.url
                                full_img_url = img_url
                            except Exception:
                                img_url = ""
                        elif e.images.all():
                            img_url = e.images.all()[0].resolved_url
                            full_img_url = img_url
                        if artist_name and artist_name not in seen_artists:
                            seen_artists[artist_name] = artist_person.id if artist_person else ""
                        artworks.append({
                            "entry": e,
                            "artist_name": artist_name,
                            "artist_person": artist_person,
                            "img_url": img_url,
                            "full_img_url": full_img_url,
                        })
                    except Exception:
                        logger.exception("site_kit artwork_gallery entry %s failed", getattr(e, "pk", None))
                artists = [{"name": k, "person_id": v} for k, v in sorted(seen_artists.items())]
                if hidden_by_privacy > 0 and request and getattr(request, "user", None) and request.user.is_authenticated and (
                    request.user.is_staff or request.user.is_superuser or _has_site_editor_access(request.user)
                ):
                    data["artwork_privacy_hint"] = (
                        f"{hidden_by_privacy} öffentliche(s) Werk(e) werden aktuell wegen der Datenschutz-Einstellung "
                        f"„Eigene Werke öffentlich zeigen“ im Benutzerprofil ausgeblendet."
                    )
            except Exception as exc:
                _record_block_error(data, request, f"artwork_gallery #{block.id}", exc)
                artworks = []
                artists = []
        data["artwork_items"] = artworks
        data["artwork_artists"] = artists
        raw_ac = cfg.get("gallery_cols")
        data["artwork_cols"] = int(raw_ac) if str(raw_ac).isdigit() and int(raw_ac) in (2, 3, 4) else 3
        data["artwork_show_filters"] = cfg.get("show_filters", True) is not False
        data["artwork_show_artist"] = cfg.get("show_entry_person", True) is not False

    elif block.block_type == "video":
        v_url = block.resolved_video_url
        provider, embed_url = _parse_video_embed(v_url)
        autoplay = bool(cfg.get("video_autoplay", False))
        if autoplay and embed_url:
            sep = "&" if "?" in embed_url else "?"
            embed_url = f"{embed_url}{sep}autoplay=1&mute=1"
        pad = block.block_padding
        data["video_src"] = v_url
        data["video_provider"] = provider
        data["video_embed_url"] = embed_url
        data["video_is_file"] = bool(block.video_file) or (bool(v_url) and not embed_url)
        data["video_padding"] = "none" if pad == "none" else ("narrow" if pad == "compact" else "normal")
        data["video_autoplay"] = autoplay

    elif block.block_type == "stats_bar":
        raw_stats = []
        for line in (block.body or "").splitlines():
            if "|" in line:
                parts = [p.strip() for p in line.split("|")]
                val_part = parts[0] if len(parts) >= 1 else ""
                lbl_part = parts[1] if len(parts) >= 2 else ""
                icon_part = parts[2][:40] if len(parts) >= 3 else ""
                mode_raw = parts[3].upper() if len(parts) >= 4 and parts[3].strip() else ("F" if icon_part else "")
                if mode_raw == "BF":
                    mode_raw = "FB"
                if mode_raw not in ("F", "B", "FB"):
                    mode_raw = "F" if icon_part else ""
                url_part = parts[4][:300] if len(parts) >= 5 else ""
                if val_part and lbl_part:
                    raw_stats.append({
                        "value": val_part[:40],
                        "label": lbl_part[:80],
                        "icon": icon_part,
                        "is_bi": icon_part.startswith("bi-"),
                        "icon_mode": mode_raw,
                        "url": url_part,
                    })
        if not raw_stats and isinstance(cfg.get("stats"), list):
            raw_stats = cfg.get("stats") or []
        if not raw_stats:
            try:
                if apps.is_installed("cal_kit"):
                    from cal_kit.models import CalendarEvent
                    ev_cnt = CalendarEvent.objects.filter(is_public=True, end_at__gte=timezone.now()).count()
                    raw_stats.append({"value": ev_cnt, "label": "Öffentliche Termine"})
                if apps.is_installed("list_kit"):
                    from list_kit.services import get_published_entries
                    news_cnt = len(get_published_entries(content_type="news", limit=100))
                    raw_stats.append({"value": news_cnt, "label": "Aktuelle News"})
                if apps.is_installed("domain_kit"):
                    from domain_kit.models import Document, Person
                    raw_stats.append({"value": Person.objects.filter(is_public=True).count(), "label": "Ansprechpartner"})
                    raw_stats.append({"value": Document.objects.filter(is_public=True).count(), "label": "Downloads"})
            except Exception:
                logger.exception("site_kit handled exception")
        data["stats"] = raw_stats

    return data


def home_view(request):
    request._ops_strict_csp = True
    system_slugs = ("news", "termine", "programm", "sys-bilder")
    page = PublicPage.objects.filter(is_home=True, is_published=True).first()
    if page is None:
        page = (
            PublicPage.objects.filter(is_published=True)
            .exclude(slug__in=system_slugs)
            .exclude(slug__startswith="programm-")
            .first()
        )
    ctx = _public_base_context(request, page=page)
    request._ds_cart_drawer_rendered = False
    blocks = []
    if page is not None:
        for b in page.blocks.filter(is_visible=True):
            blocks.append(_resolve_block_data(b, request=request))
    ctx["blocks"] = blocks
    return render(request, "site_kit/page.html", ctx)


def page_detail_view(request, slug):
    request._ops_strict_csp = True
    if slug == "termine":
        return redirect("site_kit:events_list")
    if slug == "news":
        return redirect("site_kit:news_list")
    if slug == "programm":
        return redirect("site_kit:annual_program")
    if slug.startswith("programm-"):
        return redirect("site_kit:program_detail", program_slug=slug[len("programm-"):])
    qs = PublicPage.objects.all() if (request.user.is_authenticated and request.user.is_staff) else PublicPage.objects.filter(is_published=True)
    page = get_object_or_404(qs, slug=slug)
    if page.is_home and page.is_published:
        return redirect("site_kit:home")
    ctx = _public_base_context(request, page=page)
    request._ds_cart_drawer_rendered = False
    ctx["blocks"] = [_resolve_block_data(b, request=request) for b in page.blocks.filter(is_visible=True)]
    ctx["is_draft_preview"] = not page.is_published
    return render(request, "site_kit/page.html", ctx)


def news_list_view(request):
    request._ops_strict_csp = True
    from django.core.paginator import Paginator
    sys_page = PublicPage.objects.filter(slug="news").first()
    ctx = _public_base_context(request, page=sys_page)
    ctx["extra_blocks"] = [_resolve_block_data(b) for b in sys_page.blocks.filter(is_visible=True)] if sys_page else []
    ctx["has_news_feed_block"] = any(item["block"].block_type == "news_feed" for item in ctx["extra_blocks"])
    items = []
    archive_count = 0
    if apps.is_installed("list_kit"):
        try:
            from list_kit.services import get_archived_entries, get_published_entries
            items = _attach_dynamic_entry_fields(
                _attach_news_preview_html(get_published_entries(content_type="news")),
                {},
                block_type="news_feed",
            )
            archive_count = len(get_archived_entries(content_type="news"))
        except Exception:
            items = []
    per_page = ctx.get("feeds_cfg", {}).get("news_per_page", 18)
    page_obj = Paginator(items, per_page).get_page(request.GET.get("page"))
    ctx["news_items"] = page_obj
    ctx["page_obj"] = page_obj
    ctx["archive_count"] = archive_count
    return render(request, "site_kit/news_list.html", ctx)


def news_archive_view(request):
    request._ops_strict_csp = True
    from django.core.paginator import Paginator
    ctx = _public_base_context(request)
    raw_year = (request.GET.get("jahr") or "").strip()
    sel_year = int(raw_year) if raw_year.isdigit() else None
    items = []
    years = []
    if apps.is_installed("list_kit"):
        try:
            from list_kit.services import get_archived_entries
            all_archived = get_archived_entries(content_type="news")
            years = sorted({(e.publish_at or e.created_at).year for e in all_archived}, reverse=True)
            items = _attach_news_preview_html(
                [e for e in all_archived if not sel_year or (e.publish_at or e.created_at).year == sel_year]
            )
        except Exception:
            items = []
    page_obj = Paginator(items, 20).get_page(request.GET.get("page"))
    ctx.update({
        "news_items": page_obj,
        "page_obj": page_obj,
        "archive_years": years,
        "active_year": sel_year,
    })
    return render(request, "site_kit/news_archive.html", ctx)


def news_photo_download_view(request, slug):
    import mimetypes
    import os
    from django.http import FileResponse
    if not apps.is_installed("list_kit"):
        raise Http404()
    from list_kit.models import Entry
    entry = Entry.objects.filter(slug=slug, visibility="public").first()
    if not entry and str(slug).isdigit():
        entry = Entry.objects.filter(pk=int(slug), visibility="public").first()
    if not entry:
        raise Http404()
    file_field = None
    if getattr(entry, "cover_media_asset_id", None) and getattr(entry, "cover_media_asset", None) and entry.cover_media_asset.file:
        file_field = entry.cover_media_asset.file
    elif getattr(entry, "cover_image", None):
        file_field = entry.cover_image
    else:
        first_img = entry.images.first()
        if first_img:
            if getattr(first_img, "media_asset_id", None) and getattr(first_img, "media_asset", None) and first_img.media_asset.file:
                file_field = first_img.media_asset.file
            elif getattr(first_img, "image", None):
                file_field = first_img.image
    if file_field:
        try:
            ext = os.path.splitext(file_field.name)[1].lower() or ".jpg"
            ctype, _ = mimetypes.guess_type(file_field.name)
            resp = FileResponse(file_field.open("rb"), content_type=ctype or "application/octet-stream")
            dl_name = f"{entry.slug or entry.id}{ext}"
            resp["Content-Disposition"] = f'inline; filename="{dl_name}"'
            return resp
        except Exception:
            pass
    ext_url = (entry.resolved_primary_image_url or "").strip()
    if ext_url:
        return redirect(ext_url)
    raise Http404()


def news_detail_view(request, slug):
    request._ops_strict_csp = True
    if not apps.is_installed("list_kit"):
        raise Http404()
    from list_kit.models import Entry
    from list_kit.services import get_linked_domain_document, render_safe_markdown
    qs = (
        Entry.objects.select_related("collection", "collection__template", "created_by", "cover_media_asset")
        .prefetch_related("images__media_asset")
        .filter(slug=slug, collection__template__content_type="news")
    )
    now = timezone.now()
    if not (request.user.is_authenticated and request.user.is_staff):
        entry = get_object_or_404(qs, collection__is_public=True, visibility="public")
        if entry.publish_at and entry.publish_at > now:
            raise Http404()
    else:
        entry = get_object_or_404(qs)
    ctx = _public_base_context(request)
    ctx["entry"] = entry
    ctx["is_archived"] = bool(entry.expires_at and entry.expires_at <= now)
    raw_body = (entry.notes or "").strip()
    if entry.collection.template.use_rich_notes or ("<" in raw_body and ">" in raw_body):
        ctx["rendered_body"] = _sanitize_rich_html(raw_body)
    else:
        ctx["rendered_body"] = render_safe_markdown(raw_body)
    detail_vis = _get_detail_visibility_flags(entry)
    ctx["detail_vis"] = detail_vis
    ctx["detail_show_subtitle"] = detail_vis.get("subtitle", True)
    ctx["detail_show_notes"] = detail_vis.get("notes", True)
    ctx["detail_show_date"] = detail_vis.get("start_date", True)
    ctx["detail_show_url"] = detail_vis.get("url", True)
    ctx["detail_show_document"] = detail_vis.get("document", True)
    all_cf = _enrich_custom_display(entry, detail_vis=detail_vis)
    ctx["detail_action_links"] = [cf for cf in all_cf if cf.get("type") == "url"]
    ctx["custom_display"] = [cf for cf in all_cf if cf.get("type") != "url"]
    tpl_ui_n = entry.collection.template.get_ui_style() if (entry.collection and entry.collection.template) else {}
    ctx["default_url_label"] = ((tpl_ui_n.get("default_url_label") or "").strip() if isinstance(tpl_ui_n, dict) else "") or "Mehr erfahren"
    _attach_dynamic_entry_fields([entry], {}, block_type="detail")
    ctx["detail_dynamic_fields"] = getattr(entry, "dynamic_fields", [])
    ctx["public_documents"] = list(entry.documents.filter(is_public=True)) if ctx["detail_show_document"] else []
    ctx["linked_document"] = (
        get_linked_domain_document(entry.linked_document_id, require_public=True)
        if (ctx["detail_show_document"] and entry.linked_document_id)
        else None
    )
    return render(request, "site_kit/news_detail.html", ctx)


def collection_entry_detail_view(request, pk):
    request._ops_strict_csp = True
    if not apps.is_installed("list_kit"):
        raise Http404()
    from list_kit.models import Entry
    from list_kit.services import get_linked_domain_document, render_safe_markdown

    qs = (
        Entry.objects.select_related("collection", "collection__template", "collection__owner", "created_by", "cover_media_asset")
        .prefetch_related("images__media_asset")
        .exclude(collection__template__content_type="form_inbox")
        .exclude(collection__template__is_internal_only=True)
        .exclude(collection__template__slug="protokoll")
    )
    if not (request.user.is_authenticated and request.user.is_staff):
        public_filter = Q(collection__is_public=True) & ~Q(visibility__in=("private", "draft", "restricted", "internal", "archived"))
        artwork_filter = Q(collection__template__slug="meine-werke-tpl", visibility="public")
        entry = get_object_or_404(qs.filter(public_filter | artwork_filter), pk=pk)
        if (
            not entry.collection.is_public
            and getattr(entry.collection.template, "slug", "") == "meine-werke-tpl"
        ):
            owner = getattr(entry.collection, "owner", None)
            if owner and apps.is_installed("auth_kit"):
                try:
                    from auth_kit.models import UserProfile
                    up = UserProfile.objects.filter(
                        user_id=owner.id, privacy_configured_at__isnull=False
                    ).first()
                    if up and not getattr(up, "privacy_public_artworks", True):
                        raise Http404()
                except Http404:
                    raise
                except Exception:
                    pass
    else:
        entry = get_object_or_404(qs, pk=pk)

    ctx = _public_base_context(request)
    ctx["entry"] = entry
    is_member_artwork = getattr(getattr(entry.collection, "template", None), "slug", "") == "meine-werke-tpl"
    ctx["is_member_artwork"] = is_member_artwork
    artist_person = None
    artist_name = ""
    if is_member_artwork:
        owner = getattr(entry.collection, "owner", None) or getattr(entry, "created_by", None)
        if owner and apps.is_installed("domain_kit"):
            try:
                from domain_kit.models import Person
                artist_person = Person.objects.filter(is_public=True, user_id=owner.id).first()
                if not artist_person and owner.email:
                    artist_person = Person.objects.filter(is_public=True, email__iexact=owner.email).first()
            except Exception:
                pass
        artist_name = (
            artist_person.full_name
            if artist_person
            else (owner.get_full_name() or owner.username if owner else "")
        )
    ctx["artist_person"] = artist_person
    ctx["artist_name"] = artist_name
    raw_body = (entry.notes or "").strip()
    if entry.collection.template.use_rich_notes or ("<" in raw_body and ">" in raw_body):
        ctx["rendered_body"] = _sanitize_rich_html(raw_body)
    else:
        ctx["rendered_body"] = render_safe_markdown(raw_body)
    detail_vis = _get_detail_visibility_flags(entry)
    ctx["detail_vis"] = detail_vis
    ctx["detail_show_subtitle"] = detail_vis.get("subtitle", True)
    ctx["detail_show_notes"] = detail_vis.get("notes", True)
    ctx["detail_show_date"] = detail_vis.get("start_date", True)
    ctx["detail_show_url"] = detail_vis.get("url", True)
    ctx["detail_show_document"] = detail_vis.get("document", True)
    ctx["detail_show_person"] = detail_vis.get("person", True)
    all_cf = _enrich_custom_display(entry, detail_vis=detail_vis)
    ctx["detail_action_links"] = [cf for cf in all_cf if cf.get("type") == "url"]
    ctx["custom_display"] = [cf for cf in all_cf if cf.get("type") != "url"]
    tpl_ui_e = entry.collection.template.get_ui_style() if (entry.collection and entry.collection.template) else {}
    ctx["default_url_label"] = ((tpl_ui_e.get("default_url_label") or "").strip() if isinstance(tpl_ui_e, dict) else "") or "Mehr erfahren"
    _attach_dynamic_entry_fields([entry], {}, block_type="detail")
    ctx["detail_dynamic_fields"] = getattr(entry, "dynamic_fields", [])
    try:
        from list_kit.services import resolve_entry_linked_galleries
        resolve_entry_linked_galleries([entry], limit=12)
    except Exception:
        pass
    ctx["public_documents"] = list(entry.documents.filter(is_public=True)) if ctx["detail_show_document"] else []
    ctx["linked_document"] = (
        get_linked_domain_document(entry.linked_document_id, require_public=True)
        if (ctx["detail_show_document"] and entry.linked_document_id)
        else None
    )
    _attach_public_entry_persons([entry])
    ctx["public_person"] = getattr(entry, "public_person", None) if ctx["detail_show_person"] else None

    ui = entry.collection.template.get_ui_style() if entry.collection and entry.collection.template else {}
    raw_cov = ui.get("cover_image") if isinstance(ui.get("cover_image"), dict) else {}
    _pos_legacy = {
        "left": "middle-left",
        "right": "middle-right",
        "top": "top-center",
        "bottom": "bottom-center",
    }
    raw_pos = (raw_cov.get("position") or "top-center").strip()
    norm_pos = _pos_legacy.get(raw_pos, raw_pos)
    ctx["ui"] = ui
    ctx["cover_cfg"] = {
        "position": norm_pos,
        "shape": raw_cov.get("shape") or "rounded",
        "aspect": raw_cov.get("aspect") or "auto",
        "size": raw_cov.get("size") or ("full" if not raw_cov else "md"),
        "fit": raw_cov.get("fit") or "cover",
        "wrap": bool(raw_cov.get("wrap")),
        "full_footer": bool(raw_cov.get("full_footer")),
    }
    ctx["main_media_asset"] = getattr(entry, "resolved_primary_media_asset", None)
    ctx["main_image_url"] = getattr(entry, "resolved_primary_image_url", "") or ""
    entry_tpl = getattr(entry.collection, "template", None) if entry.collection else None
    if getattr(entry_tpl, "use_start_date", False) and getattr(entry, "start_date", None):
        ctx["display_date"] = timezone.localtime(entry.start_date).strftime("%d.%m.%Y")
    elif bool(ui.get("show_date", False)) and getattr(entry, "created_at", None):
        ctx["display_date"] = timezone.localtime(entry.created_at).strftime("%d.%m.%Y")
    else:
        ctx["display_date"] = ""
    return render(request, "site_kit/entry_detail.html", ctx)


def _serialize_recap_entry(entry) -> dict | None:
    """Convert a public list_kit.Entry into a compact recap album dict with photos & Lightbox URLs."""
    if not entry or getattr(entry, "visibility", "") != "public":
        return None
    photos = []
    seen = set()
    for img in entry.images.all():
        full_url = img.resolved_url
        if not full_url or full_url in seen:
            continue
        seen.add(full_url)
        ma = img.media_asset if img.media_asset_id else None
        thumb = (ma.get_variant("thumb").get("url") or ma.get_variant("md").get("url") or ma.url) if ma else full_url
        photos.append({
            "src": thumb,
            "full_src": full_url,
            "caption": img.caption or entry.title,
        })
    if not photos:
        cov_asset = entry.cover_media_asset if entry.cover_media_asset_id else None
        cov_url = (cov_asset.get_variant("md").get("url") or cov_asset.url) if cov_asset else (entry.resolved_cover_url or "")
        if cov_url:
            photos.append({"src": cov_url, "full_src": cov_asset.url if cov_asset else cov_url, "caption": entry.title})
    if not photos:
        return None
    dt = entry.start_date or entry.created_at
    return {
        "entry_id": entry.id,
        "title": entry.title,
        "notes": (entry.notes or "").strip(),
        "year": dt.year if dt else None,
        "photo_count": len(photos),
        "photos": photos,
        "detail_url": reverse("site_kit:collection_entry_detail", args=[entry.id]),
    }


def _load_public_recap_album(entry_id: int | None) -> dict | None:
    if not entry_id or not apps.is_installed("list_kit"):
        return None
    try:
        from list_kit.models import Entry as ListEntry
        entry = (
            ListEntry.objects.filter(pk=entry_id, visibility="public")
            .select_related("cover_media_asset")
            .prefetch_related("images__media_asset")
            .first()
        )
        return _serialize_recap_entry(entry)
    except Exception:
        return None


def _resolve_offering_recaps(offerings: list) -> dict[int, dict]:
    """Batch-resolve public recap albums for OfferingTemplates (1. direct, 2. own event, 3. prior year same title)."""
    if not offerings or not apps.is_installed("list_kit") or not apps.is_installed("cal_kit"):
        return {}
    try:
        from cal_kit.models import CalendarEvent, OfferingTemplate
        from list_kit.models import Entry as ListEntry

        offering_ids = [o.id for o in offerings if getattr(o, "id", None)]
        titles_lower = {((o.title or "").strip().lower()) for o in offerings if (o.title or "").strip()}

        # Candidate entry IDs from direct offerings, their events, and same-title prior offerings/events
        ev_recaps_by_off: dict[int, list[int]] = {}
        for ev in (
            CalendarEvent.objects.filter(offering_template_id__in=offering_ids, recap_entry_id__isnull=False)
            .order_by("-start_at")
            .values("offering_template_id", "recap_entry_id")
        ):
            ev_recaps_by_off.setdefault(ev["offering_template_id"], []).append(ev["recap_entry_id"])

        prior_by_title: dict[str, list[int]] = {}
        if titles_lower:
            other_offs = list(
                OfferingTemplate.objects.exclude(id__in=offering_ids)
                .filter(recap_entry_id__isnull=False)
                .order_by("-created_at")
                .values("id", "title", "recap_entry_id")
            )
            for oo in other_offs:
                tl = (oo["title"] or "").strip().lower()
                if tl in titles_lower:
                    prior_by_title.setdefault(tl, []).append(oo["recap_entry_id"])
            for pev in (
                CalendarEvent.objects.filter(recap_entry_id__isnull=False, offering_template__isnull=False)
                .exclude(offering_template_id__in=offering_ids)
                .select_related("offering_template")
                .order_by("-start_at")
                .values("offering_template__title", "recap_entry_id")[:200]
            ):
                tl = (pev["offering_template__title"] or "").strip().lower()
                if tl in titles_lower:
                    prior_by_title.setdefault(tl, []).append(pev["recap_entry_id"])

        all_candidate_ids = set()
        for o in offerings:
            if getattr(o, "recap_entry_id", None):
                all_candidate_ids.add(o.recap_entry_id)
            for eid in ev_recaps_by_off.get(o.id, []):
                all_candidate_ids.add(eid)
            for eid in prior_by_title.get((o.title or "").strip().lower(), []):
                all_candidate_ids.add(eid)

        if not all_candidate_ids:
            return {}

        entries_map = {}
        for e in (
            ListEntry.objects.filter(pk__in=all_candidate_ids, visibility="public")
            .select_related("cover_media_asset")
            .prefetch_related("images__media_asset")
        ):
            ser = _serialize_recap_entry(e)
            if ser:
                entries_map[e.id] = ser

        result = {}
        for o in offerings:
            chosen = None
            if getattr(o, "recap_entry_id", None) and o.recap_entry_id in entries_map:
                chosen = entries_map[o.recap_entry_id]
            if not chosen:
                for eid in ev_recaps_by_off.get(o.id, []):
                    if eid in entries_map:
                        chosen = entries_map[eid]
                        break
            if not chosen:
                for eid in prior_by_title.get((o.title or "").strip().lower(), []):
                    if eid in entries_map:
                        chosen = entries_map[eid]
                        break
            if chosen:
                result[o.id] = chosen
        return result
    except Exception:
        return {}


def _resolve_program_recap(program_obj, items: list) -> dict | None:
    """Aggregate public recap photos for a Program (direct program recap + all offering/event recaps + prior-year fallback)."""
    if not apps.is_installed("list_kit"):
        return None
    photos = []
    seen_urls = set()
    albums = []
    seen_eids = set()

    def _absorb(rec: dict | None):
        if not rec or not rec.get("photos"):
            return
        eid = rec.get("entry_id")
        if eid and eid not in seen_eids:
            seen_eids.add(eid)
            albums.append({
                "title": rec["title"],
                "detail_url": rec["detail_url"],
                "photo_count": rec["photo_count"],
            })
        for p in rec["photos"]:
            key = p.get("full_src") or p.get("src")
            if not key or key in seen_urls:
                continue
            seen_urls.add(key)
            photos.append(p)

    # 1) Direct program recap album
    if program_obj and getattr(program_obj, "recap_entry_id", None):
        _absorb(_load_public_recap_album(program_obj.recap_entry_id))

    # 2) All offering / event recaps inside this program
    if items is not None:
        for it in items:
            _absorb(it.get("recap"))
    elif program_obj and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent, OfferingTemplate
            own_eids = list(
                OfferingTemplate.objects.filter(program=program_obj, recap_entry_id__isnull=False)
                .values_list("recap_entry_id", flat=True)[:20]
            )
            own_eids.extend(
                CalendarEvent.objects.filter(offering_template__program=program_obj, recap_entry_id__isnull=False)
                .values_list("recap_entry_id", flat=True)[:20]
            )
            for eid in own_eids:
                if eid not in seen_eids:
                    _absorb(_load_public_recap_album(eid))
        except Exception:
            pass

    is_prior = False
    source_title = getattr(program_obj, "title", "") if program_obj else ""

    # 3) Prior-year Program fallback when a new program has no recaps yet
    if not photos and program_obj and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent, OfferingTemplate, Program
            base_title = re.sub(r"\b20\d{2}\b", "", (program_obj.title or "")).strip()
            base_norm = re.sub(r"\s+", " ", base_title).lower()
            if base_norm:
                other_progs = Program.objects.exclude(pk=program_obj.pk).order_by("-created_at", "-id")
                for op in other_progs:
                    op_norm = re.sub(r"\s+", " ", re.sub(r"\b20\d{2}\b", "", (op.title or "")).strip()).lower()
                    if op_norm != base_norm:
                        continue
                    if getattr(op, "recap_entry_id", None):
                        _absorb(_load_public_recap_album(op.recap_entry_id))
                    c_eids = list(
                        OfferingTemplate.objects.filter(program=op, recap_entry_id__isnull=False)
                        .values_list("recap_entry_id", flat=True)[:20]
                    )
                    c_eids.extend(
                        CalendarEvent.objects.filter(offering_template__program=op, recap_entry_id__isnull=False)
                        .values_list("recap_entry_id", flat=True)[:20]
                    )
                    for eid in c_eids:
                        if eid not in seen_eids:
                            _absorb(_load_public_recap_album(eid))
                    if photos:
                        is_prior = True
                        source_title = op.title
                        break
        except Exception:
            pass

    if not photos:
        return None
    return {
        "photo_count": len(photos),
        "photos": photos,
        "albums": albums,
        "is_prior": is_prior,
        "source_title": source_title,
        "primary_album_url": albums[0]["detail_url"] if len(albums) == 1 else reverse("site_kit:images_hub") + "?quelle=nachlesen",
    }


def images_hub_view(request):
    request._ops_strict_csp = True
    """Öffentliche Bilderseite (/bilder/): Standardmäßig Alben-Übersicht, Einzelbilder bei Suche/Tag oder Umschaltung."""
    from collections import OrderedDict
    import random
    from django.core.paginator import Paginator

    sys_page = PublicPage.objects.filter(slug="sys-bilder").first()
    ctx = _public_base_context(request, page=sys_page)
    cfg = SiteConfig.get_solo()
    feeds_cfg = _get_feeds_config(cfg)
    ctx["feeds_cfg"] = feeds_cfg
    ctx["extra_blocks"] = [_resolve_block_data(b, request=request) for b in sys_page.blocks.filter(is_visible=True)] if sys_page else []

    active_source = (request.GET.get("quelle") or "").strip().lower()
    active_album = (request.GET.get("album") or "").strip()
    active_artist = (request.GET.get("kuenstler") or "").strip()
    active_year = (request.GET.get("jahr") or "").strip()
    active_tag = (request.GET.get("tag") or "").strip()
    active_query = (request.GET.get("q") or "").strip()
    active_sort = (request.GET.get("sort") or "pinned").strip().lower()
    if active_sort not in ("pinned", "newest", "title", "random"):
        active_sort = "pinned"

    req_view = (request.GET.get("ansicht") or "").strip().lower()
    if req_view in ("masonry", "grid_3", "grid_2", "grid_4", "photos"):
        active_view = "photos"
    elif req_view == "albums":
        active_view = "albums"
    else:
        # Default: Alben-Übersicht; bei Suche, Tag oder konkretem Künstler automatisch Einzelbilder zeigen
        active_view = "photos" if (active_query or active_tag or active_artist) else "albums"

    all_photos = []
    all_albums = []
    collections_map = {}
    artists_set = set()
    years_set = set()
    tags_set = set()
    seen_urls = set()

    # Ermittle Entry-IDs, die als Kurs-/Termin-Nachlese verknüpft sind
    recap_entry_ids = set()
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent, OfferingTemplate, Program
            recap_entry_ids.update(
                CalendarEvent.objects.filter(recap_entry_id__isnull=False).values_list("recap_entry_id", flat=True)
            )
            recap_entry_ids.update(
                OfferingTemplate.objects.filter(recap_entry_id__isnull=False).values_list("recap_entry_id", flat=True)
            )
            recap_entry_ids.update(
                Program.objects.filter(recap_entry_id__isnull=False).values_list("recap_entry_id", flat=True)
            )
        except Exception:
            pass

    def _collect_tags(entry, media_asset=None):
        found = []
        cat_lbl = (getattr(entry, "category_label", "") or "").strip()
        if cat_lbl:
            found.append(cat_lbl)
        if media_asset and getattr(media_asset, "tags", ""):
            for t in str(media_asset.tags).split(","):
                ts = t.strip()
                if ts:
                    found.append(ts)
        out, seen_t = [], set()
        for t in found:
            tl = t.lower()
            if tl not in seen_t:
                seen_t.add(tl)
                out.append(t)
        return out

    def _add_photo(
        *,
        src,
        full_src,
        title,
        subtitle,
        caption,
        source_key,
        source_label,
        album_slug,
        album_title,
        artist_name,
        artist_person_id,
        credit,
        tags,
        is_pinned,
        created_at,
        year,
        detail_url,
        media_asset=None,
    ):
        if not src:
            return
        dedupe_key = (source_key, src)
        if dedupe_key in seen_urls:
            return
        seen_urls.add(dedupe_key)
        if album_slug and album_title:
            collections_map[album_slug] = album_title
        if artist_name:
            artists_set.add(artist_name)
        if year:
            years_set.add(str(year))
        for t in tags:
            tags_set.add(t)
        all_photos.append({
            "src": src,
            "full_src": full_src or src,
            "title": title,
            "subtitle": subtitle,
            "caption": caption,
            "source_key": source_key,
            "source_label": source_label,
            "album_slug": album_slug,
            "album_title": album_title,
            "artist_name": artist_name,
            "artist_person_id": artist_person_id,
            "credit": credit or artist_name,
            "tags": tags,
            "is_pinned": bool(is_pinned),
            "created_at": created_at,
            "year": str(year) if year else "",
            "detail_url": detail_url,
            "media_asset": media_asset,
        })

    def _add_album(
        *,
        title,
        subtitle,
        cover_src,
        preview_thumbs,
        photo_count,
        source_key,
        source_label,
        album_slug,
        collection_title,
        artist_name,
        artist_person_id,
        tags,
        is_pinned,
        created_at,
        year,
        detail_url,
    ):
        if not cover_src or photo_count <= 0:
            return
        if album_slug and collection_title:
            collections_map[album_slug] = collection_title
        if artist_name:
            artists_set.add(artist_name)
        if year:
            years_set.add(str(year))
        for t in tags:
            tags_set.add(t)
        all_albums.append({
            "title": title,
            "subtitle": subtitle,
            "cover_src": cover_src,
            "preview_thumbs": preview_thumbs[:3],
            "photo_count": photo_count,
            "source_key": source_key,
            "source_label": source_label,
            "album_slug": album_slug,
            "collection_title": collection_title,
            "artist_name": artist_name,
            "artist_person_id": artist_person_id,
            "tags": tags,
            "is_pinned": bool(is_pinned),
            "created_at": created_at,
            "year": str(year) if year else "",
            "detail_url": detail_url,
        })

    if apps.is_installed("list_kit"):
        from list_kit.models import Entry as ListEntry

        # 1) Echte öffentliche Bildergalerien / Fotoalben / Nachlesen
        if feeds_cfg.get("images_include_galleries", True):
            gal_entries = (
                ListEntry.objects.filter(
                    collection__is_public=True,
                    visibility="public",
                )
                .filter(
                    Q(collection__template__content_type="gallery")
                    | Q(collection__template__slug__in=["fotoalbum", "foto-galerie-tpl"])
                )
                .select_related("collection", "collection__template", "cover_media_asset")
                .prefetch_related("images__media_asset")
                .order_by("-is_pinned", "position", "-created_at")
            )
            for e in gal_entries:
                det_url = reverse("site_kit:collection_entry_detail", args=[e.id])
                is_recap = (e.id in recap_entry_ids) or (e.collection.slug == "nachlesen")
                s_key = "nachlesen" if is_recap else "galerien"
                s_lbl = "Nachlese" if is_recap else "Galerie"
                dt = e.start_date or e.created_at
                yr = dt.year if dt else None

                entry_thumbs = []
                entry_tags = _collect_tags(e, e.cover_media_asset if e.cover_media_asset_id else None)
                entry_photo_urls = set()

                cov_asset = e.cover_media_asset if e.cover_media_asset_id else None
                cov_url, cov_full = "", ""
                if cov_asset:
                    cov_url = cov_asset.get_variant("md").get("url") or cov_asset.url
                    cov_full = cov_asset.url or cov_url
                elif e.cover_image:
                    try:
                        cov_url = e.cover_image.url
                        cov_full = cov_url
                    except Exception:
                        cov_url = ""
                if cov_url:
                    entry_photo_urls.add(cov_full or cov_url)
                    entry_thumbs.append(cov_url)
                    _add_photo(
                        src=cov_url,
                        full_src=cov_full,
                        title=e.title,
                        subtitle=e.resolved_subtitle,
                        caption=e.title,
                        source_key=s_key,
                        source_label=s_lbl,
                        album_slug=e.collection.slug,
                        album_title=e.collection.title,
                        artist_name="",
                        artist_person_id=None,
                        credit=getattr(cov_asset, "copyright_credit", "") if cov_asset else "",
                        tags=entry_tags,
                        is_pinned=e.is_pinned,
                        created_at=dt,
                        year=yr,
                        detail_url=det_url,
                        media_asset=cov_asset,
                    )
                for img in e.images.all():
                    url = img.resolved_url
                    if not url:
                        continue
                    ma = img.media_asset if img.media_asset_id else None
                    thumb = (ma.get_variant("thumb").get("url") or ma.get_variant("md").get("url") or ma.url) if ma else url
                    if url not in entry_photo_urls:
                        entry_photo_urls.add(url)
                        if len(entry_thumbs) < 4:
                            entry_thumbs.append(thumb)
                    itags = _collect_tags(e, ma)
                    for t in itags:
                        if t not in entry_tags:
                            entry_tags.append(t)
                    _add_photo(
                        src=(ma.get_variant("md").get("url") or ma.url) if ma else url,
                        full_src=url,
                        title=img.caption or e.title,
                        subtitle=e.title if img.caption else e.resolved_subtitle,
                        caption=f"{e.title} – {img.caption}" if img.caption else e.title,
                        source_key=s_key,
                        source_label=s_lbl,
                        album_slug=e.collection.slug,
                        album_title=e.collection.title,
                        artist_name="",
                        artist_person_id=None,
                        credit=getattr(ma, "copyright_credit", "") if ma else "",
                        tags=itags,
                        is_pinned=e.is_pinned,
                        created_at=dt,
                        year=yr,
                        detail_url=det_url,
                        media_asset=ma,
                    )
                if entry_thumbs:
                    _add_album(
                        title=e.title,
                        subtitle=e.resolved_subtitle or (e.notes[:120] if e.notes else ""),
                        cover_src=entry_thumbs[0],
                        preview_thumbs=entry_thumbs[1:4],
                        photo_count=len(entry_photo_urls),
                        source_key=s_key,
                        source_label=s_lbl,
                        album_slug=e.collection.slug,
                        collection_title=e.collection.title,
                        artist_name="",
                        artist_person_id=None,
                        tags=entry_tags,
                        is_pinned=e.is_pinned,
                        created_at=dt,
                        year=yr,
                        detail_url=det_url,
                    )

        # 2) Öffentliche Mitglieder-Werke (pro Künstler als 1 Album gruppiert!)
        if feeds_cfg.get("images_include_artworks", True):
            person_by_uid, person_by_email = {}, {}
            if apps.is_installed("domain_kit"):
                try:
                    from domain_kit.models import Person
                    for p in Person.objects.filter(is_public=True):
                        if getattr(p, "user_id", None):
                            person_by_uid[p.user_id] = p
                        if p.email:
                            person_by_email[p.email.lower()] = p
                except Exception:
                    pass
            privacy_by_uid = {}
            if apps.is_installed("auth_kit"):
                try:
                    from auth_kit.models import UserProfile
                    for up in UserProfile.objects.filter(privacy_configured_at__isnull=False):
                        privacy_by_uid[up.user_id] = up
                except Exception:
                    pass
            aw_entries = (
                ListEntry.objects.filter(
                    collection__template__slug="meine-werke-tpl",
                    visibility="public",
                )
                .select_related("collection__owner", "cover_media_asset")
                .prefetch_related("images__media_asset")
                .order_by("-is_pinned", "position", "-created_at")
            )
            artist_albums = OrderedDict()
            for e in aw_entries:
                owner = getattr(e.collection, "owner", None)
                if owner and owner.id in privacy_by_uid:
                    if not getattr(privacy_by_uid[owner.id], "privacy_public_artworks", True):
                        continue
                artist_person = None
                if owner:
                    artist_person = person_by_uid.get(owner.id)
                    if not artist_person and owner.email:
                        artist_person = person_by_email.get(owner.email.lower())
                artist_name = (
                    artist_person.full_name
                    if artist_person
                    else (owner.get_full_name() or owner.username if owner else "Mitglieder")
                )
                det_url = reverse("site_kit:collection_entry_detail", args=[e.id])
                dt = e.created_at
                yr = dt.year if dt else None
                cov_asset = e.cover_media_asset if e.cover_media_asset_id else None
                cov_url, cov_full = "", ""
                if cov_asset:
                    cov_url = cov_asset.get_variant("md").get("url") or cov_asset.url
                    cov_full = cov_asset.url or cov_url
                elif e.cover_image:
                    try:
                        cov_url = e.cover_image.url
                        cov_full = cov_url
                    except Exception:
                        cov_url = ""

                ab = artist_albums.setdefault(artist_name, {
                    "thumbs": [],
                    "count": 0,
                    "tags": [],
                    "is_pinned": False,
                    "created_at": dt,
                    "year": yr,
                    "person_id": artist_person.id if artist_person else None,
                })
                if e.is_pinned:
                    ab["is_pinned"] = True
                if dt and (not ab["created_at"] or dt > ab["created_at"]):
                    ab["created_at"] = dt
                    ab["year"] = dt.year

                if cov_url:
                    if len(ab["thumbs"]) < 4:
                        ab["thumbs"].append(cov_url)
                    ab["count"] += 1
                    ctags = _collect_tags(e, cov_asset)
                    for t in ctags:
                        if t not in ab["tags"]:
                            ab["tags"].append(t)
                    _add_photo(
                        src=cov_url,
                        full_src=cov_full,
                        title=e.title,
                        subtitle=e.resolved_subtitle,
                        caption=f"{e.title} ({artist_name})" if artist_name else e.title,
                        source_key="werke",
                        source_label="Mitglieder-Werk",
                        album_slug="mitglieder-werke",
                        album_title="Mitglieder-Werke",
                        artist_name=artist_name,
                        artist_person_id=artist_person.id if artist_person else None,
                        credit=(getattr(cov_asset, "copyright_credit", "") if cov_asset else "") or artist_name,
                        tags=ctags,
                        is_pinned=e.is_pinned,
                        created_at=dt,
                        year=yr,
                        detail_url=det_url,
                        media_asset=cov_asset,
                    )
                for img in e.images.all():
                    url = img.resolved_url
                    if not url:
                        continue
                    ma = img.media_asset if img.media_asset_id else None
                    thumb = (ma.get_variant("md").get("url") or ma.url) if ma else url
                    if len(ab["thumbs"]) < 4:
                        ab["thumbs"].append(thumb)
                    ab["count"] += 1
                    itags = _collect_tags(e, ma)
                    for t in itags:
                        if t not in ab["tags"]:
                            ab["tags"].append(t)
                    _add_photo(
                        src=thumb,
                        full_src=url,
                        title=img.caption or e.title,
                        subtitle=e.resolved_subtitle,
                        caption=f"{e.title} – {img.caption}" if img.caption else e.title,
                        source_key="werke",
                        source_label="Mitglieder-Werk",
                        album_slug="mitglieder-werke",
                        album_title="Mitglieder-Werke",
                        artist_name=artist_name,
                        artist_person_id=artist_person.id if artist_person else None,
                        credit=(getattr(ma, "copyright_credit", "") if ma else "") or artist_name,
                        tags=itags,
                        is_pinned=e.is_pinned,
                        created_at=dt,
                        year=yr,
                        detail_url=det_url,
                        media_asset=ma,
                    )

            from urllib.parse import urlencode
            for a_name, ab in artist_albums.items():
                if not ab["thumbs"]:
                    continue
                artist_url = f"{reverse('site_kit:images_hub')}?{urlencode({'quelle': 'werke', 'kuenstler': a_name, 'ansicht': 'photos'})}"
                _add_album(
                    title=f"Werke von {a_name}",
                    subtitle="Mitglieder-Portfolio",
                    cover_src=ab["thumbs"][0],
                    preview_thumbs=ab["thumbs"][1:4],
                    photo_count=ab["count"],
                    source_key="werke",
                    source_label="Mitglieder-Werke",
                    album_slug="mitglieder-werke",
                    collection_title="Mitglieder-Werke",
                    artist_name=a_name,
                    artist_person_id=ab["person_id"],
                    tags=ab["tags"],
                    is_pinned=ab["is_pinned"],
                    created_at=ab["created_at"],
                    year=ab["year"],
                    detail_url=artist_url,
                )

        # 3) Optional: Bilder aus öffentlichen Listen (als 1 Album pro Liste)
        if feeds_cfg.get("images_include_lists", False):
            list_entries = (
                ListEntry.objects.filter(
                    collection__is_public=True,
                    collection__template__content_type="list",
                    visibility="public",
                )
                .exclude(collection__template__slug__in=["fotoalbum", "foto-galerie-tpl", "meine-werke-tpl"])
                .select_related("collection", "cover_media_asset")
                .prefetch_related("images__media_asset")
                .order_by("-is_pinned", "position", "-created_at")
            )
            list_col_albums = OrderedDict()
            for e in list_entries:
                det_url = reverse("site_kit:collection_entry_detail", args=[e.id])
                dt = e.created_at
                yr = dt.year if dt else None
                cov_asset = e.cover_media_asset if e.cover_media_asset_id else None
                cov_url, cov_full = "", ""
                if cov_asset:
                    cov_url = cov_asset.get_variant("md").get("url") or cov_asset.url
                    cov_full = cov_asset.url or cov_url
                elif e.cover_image:
                    try:
                        cov_url = e.cover_image.url
                        cov_full = cov_url
                    except Exception:
                        cov_url = ""
                lb = list_col_albums.setdefault(e.collection.slug, {
                    "title": e.collection.title, "thumbs": [], "count": 0, "tags": [],
                    "is_pinned": False, "created_at": dt, "year": yr,
                })
                if cov_url:
                    if len(lb["thumbs"]) < 4:
                        lb["thumbs"].append(cov_url)
                    lb["count"] += 1
                    _add_photo(
                        src=cov_url, full_src=cov_full, title=e.title, subtitle=e.resolved_subtitle,
                        caption=e.title, source_key="listen", source_label="Liste",
                        album_slug=e.collection.slug, album_title=e.collection.title,
                        artist_name="", artist_person_id=None,
                        credit=getattr(cov_asset, "copyright_credit", "") if cov_asset else "",
                        tags=_collect_tags(e, cov_asset), is_pinned=e.is_pinned,
                        created_at=dt, year=yr, detail_url=det_url, media_asset=cov_asset,
                    )
                for img in e.images.all():
                    url = img.resolved_url
                    if not url:
                        continue
                    ma = img.media_asset if img.media_asset_id else None
                    thumb = (ma.get_variant("md").get("url") or ma.url) if ma else url
                    if len(lb["thumbs"]) < 4:
                        lb["thumbs"].append(thumb)
                    lb["count"] += 1
                    _add_photo(
                        src=thumb, full_src=url, title=img.caption or e.title,
                        subtitle=e.title if img.caption else e.resolved_subtitle,
                        caption=f"{e.title} – {img.caption}" if img.caption else e.title,
                        source_key="listen", source_label="Liste",
                        album_slug=e.collection.slug, album_title=e.collection.title,
                        artist_name="", artist_person_id=None,
                        credit=getattr(ma, "copyright_credit", "") if ma else "",
                        tags=_collect_tags(e, ma), is_pinned=e.is_pinned,
                        created_at=dt, year=yr, detail_url=det_url, media_asset=ma,
                    )
            from urllib.parse import urlencode
            for c_slug, lb in list_col_albums.items():
                if not lb["thumbs"]:
                    continue
                _add_album(
                    title=lb["title"], subtitle="Themen & Listen",
                    cover_src=lb["thumbs"][0], preview_thumbs=lb["thumbs"][1:4],
                    photo_count=lb["count"], source_key="listen", source_label="Liste",
                    album_slug=c_slug, collection_title=lb["title"],
                    artist_name="", artist_person_id=None, tags=lb["tags"],
                    is_pinned=lb["is_pinned"], created_at=lb["created_at"], year=lb["year"],
                    detail_url=f"{reverse('site_kit:images_hub')}?{urlencode({'quelle': 'listen', 'album': c_slug, 'ansicht': 'photos'})}",
                )

        # 4) Optional: Bilder aus öffentlichen News
        if feeds_cfg.get("images_include_news", False):
            news_entries = (
                ListEntry.objects.filter(
                    collection__is_public=True,
                    collection__template__content_type="news",
                    visibility="public",
                )
                .select_related("collection", "cover_media_asset")
                .order_by("-is_pinned", "-created_at")[:60]
            )
            news_thumbs, news_count, news_dt = [], 0, None
            for e in news_entries:
                det_url = reverse("site_kit:news_detail", args=[e.slug]) if e.slug else reverse("site_kit:collection_entry_detail", args=[e.id])
                dt = e.created_at
                yr = dt.year if dt else None
                cov_asset = e.cover_media_asset if e.cover_media_asset_id else None
                cov_url, cov_full = "", ""
                if cov_asset:
                    cov_url = cov_asset.get_variant("md").get("url") or cov_asset.url
                    cov_full = cov_asset.url or cov_url
                elif e.cover_image:
                    try:
                        cov_url = e.cover_image.url
                        cov_full = cov_url
                    except Exception:
                        cov_url = ""
                if cov_url:
                    if len(news_thumbs) < 4:
                        news_thumbs.append(cov_url)
                    news_count += 1
                    news_dt = news_dt or dt
                    _add_photo(
                        src=cov_url, full_src=cov_full, title=e.title, subtitle=e.resolved_subtitle,
                        caption=e.title, source_key="news", source_label="News",
                        album_slug=e.collection.slug, album_title=e.collection.title,
                        artist_name="", artist_person_id=None,
                        credit=getattr(cov_asset, "copyright_credit", "") if cov_asset else "",
                        tags=_collect_tags(e, cov_asset), is_pinned=e.is_pinned,
                        created_at=dt, year=yr, detail_url=det_url, media_asset=cov_asset,
                    )
            if news_thumbs:
                _add_album(
                    title="News & Aktuelles", subtitle="Bilder aus Beiträgen",
                    cover_src=news_thumbs[0], preview_thumbs=news_thumbs[1:4],
                    photo_count=news_count, source_key="news", source_label="News",
                    album_slug="news", collection_title="News & Aktuelles",
                    artist_name="", artist_person_id=None, tags=[],
                    is_pinned=False, created_at=news_dt, year=news_dt.year if news_dt else None,
                    detail_url=f"{reverse('site_kit:images_hub')}?quelle=news&ansicht=photos",
                )

    has_recaps = any(a["source_key"] == "nachlesen" for a in all_albums)

    # Filter konsistent auf Alben UND Einzelbilder anwenden
    def _matches(item, is_album=False):
        if active_source in ("nachlesen", "galerien", "werke", "listen", "news"):
            if item["source_key"] != active_source:
                return False
        if active_album and item["album_slug"] != active_album:
            return False
        if active_artist and (item["artist_name"] or "").lower() != active_artist.lower():
            return False
        if active_year and (item.get("year") or "") != active_year:
            return False
        if active_tag:
            tl = active_tag.lower()
            if not any(t.lower() == tl for t in item["tags"]):
                return False
        if active_query:
            ql = active_query.lower()
            hay = " ".join([
                item.get("title") or "",
                item.get("subtitle") or "",
                item.get("artist_name") or "",
                item.get("collection_title" if is_album else "album_title") or "",
                " ".join(item.get("tags") or []),
            ]).lower()
            if ql not in hay:
                return False
        return True

    filtered_albums = [a for a in all_albums if _matches(a, is_album=True)]
    filtered_photos = [p for p in all_photos if _matches(p, is_album=False)]

    def _sort_list(lst):
        if active_sort == "title":
            lst.sort(key=lambda x: (not x["is_pinned"], (x["title"] or "").lower()))
        elif active_sort == "newest":
            lst.sort(key=lambda x: x["created_at"] or timezone.now(), reverse=True)
        elif active_sort == "random":
            pinned_part = [x for x in lst if x["is_pinned"]]
            rest_part = [x for x in lst if not x["is_pinned"]]
            random.shuffle(rest_part)
            lst[:] = pinned_part + rest_part
        else:
            lst.sort(key=lambda x: (0 if x["is_pinned"] else 1, -(x["created_at"].timestamp() if x["created_at"] else 0)))

    _sort_list(filtered_albums)
    _sort_list(filtered_photos)

    if active_view == "albums":
        paginator = Paginator(filtered_albums, 18)
        page_obj = paginator.get_page(request.GET.get("page") or 1)
        page_albums = page_obj.object_list
        page_photos = []
    else:
        per_page = int(feeds_cfg.get("images_per_page") or 36)
        paginator = Paginator(filtered_photos, per_page)
        page_obj = paginator.get_page(request.GET.get("page") or 1)
        page_albums = []
        page_photos = page_obj.object_list

    ctx.update({
        "page_obj": page_obj,
        "albums": page_albums,
        "photos": page_photos,
        "total_albums": len(filtered_albums),
        "total_photos": len(filtered_photos),
        "has_recaps": has_recaps,
        "available_albums": sorted(collections_map.items(), key=lambda x: x[1].lower()),
        "available_artists": sorted(artists_set, key=lambda s: s.lower()),
        "available_years": sorted(years_set, reverse=True),
        "available_tags": sorted(tags_set, key=lambda s: s.lower())[:30],
        "active_source": active_source,
        "active_album": active_album,
        "active_artist": active_artist,
        "active_year": active_year,
        "active_tag": active_tag,
        "active_query": active_query,
        "active_sort": active_sort,
        "active_view": active_view,
    })
    return render(request, "site_kit/images_hub.html", ctx)


def _is_event_past(ev, now=None) -> bool:
    """Prüft, ob ein Termin (inkl. Serienterminen) vollständig in der Vergangenheit liegt."""
    now = now or timezone.now()
    if getattr(ev, "recurrence_rule", "none") in ("", "none"):
        return bool(ev.end_at and ev.end_at < now)
    from datetime import timedelta
    if hasattr(ev, "get_occurrences"):
        for _occ in ev.get_occurrences(now, now + timedelta(days=365 * 3), max_count=1):
            return False
        return True
    return bool(ev.end_at and ev.end_at < now)


def _bundle_event_items(items, now=None, min_sessions=2):
    """Bündelt zusammengehörige Termin-Payloads zu Kurs-Gruppen.

    Schlüssel: wiederkehrendes Event -> ``ev:<id>``; sonst Kursvorlage -> ``tpl:<id>``;
    sonst Einzeltermin. Gruppen mit weniger als ``min_sessions`` Terminen werden als
    normale Einzeltermine zurückgegeben. Ergebnis ist nach (nächstem) Termin sortiert.
    """
    now = now or timezone.now()
    buckets = {}
    order = []
    for it in items:
        ev = it["event"]
        if getattr(ev, "recurrence_rule", "none") not in ("", "none"):
            key = f"ev:{ev.id}"
        elif getattr(ev, "offering_template_id", None):
            key = f"tpl:{ev.offering_template_id}"
        else:
            key = None
        if key is None:
            order.append(("single", it))
            continue
        if key not in buckets:
            buckets[key] = []
            order.append(("bucket", key))
        buckets[key].append(it)

    result = []
    for kind, ref in order:
        if kind == "single":
            result.append(ref)
            continue
        sessions = sorted(buckets[ref], key=lambda s: s["start_at"])
        if len(sessions) < min_sessions:
            result.extend(sessions)
            continue
        next_session = next((s for s in sessions if s["end_at"] >= now), sessions[0])
        first = next_session["event"]
        tpl = getattr(first, "offering_template", None) if ref.startswith("tpl:") else None
        reg_src = next((s for s in sessions if s["end_at"] >= now and s["allow_registration"]), next_session)
        upcoming_count = sum(1 for s in sessions if s["end_at"] >= now)
        result.append({
            "is_course": True,
            "is_past": upcoming_count == 0,
            "key": ref.replace(":", "-"),
            "event": first,
            "title": tpl.title if tpl else next_session["title"],
            "sessions": sessions,
            "next_session": next_session,
            "total_count": len(sessions),
            "upcoming_count": upcoming_count,
            "start_at": next_session["start_at"],
            "end_at": next_session["end_at"],
            "all_day": next_session["all_day"],
            "location": next_session["location"],
            "description": next_session["description"],
            "description_plain": next_session.get("description_plain", next_session.get("description", "")),
            "image_url": next_session["image_url"],
            "category": next_session["category"],
            "instructor_name": next_session["instructor_name"],
            "allow_registration": bool(reg_src["allow_registration"] and upcoming_count > 0),
            "max_participants": reg_src["max_participants"],
            "reg_count": reg_src["reg_count"],
            "is_full": reg_src["is_full"],
            "seats_left": reg_src["seats_left"],
            "reg_event": reg_src["event"],
        })
    result.sort(key=lambda r: r["start_at"])
    return result


def _build_events_list_data(request=None) -> dict:
    events = []
    categories = []
    grouped_events = []
    event_years = []
    active_year = None
    active_calendar = (request.GET.get("kalender") or "").strip() if request else ""
    raw_year = (request.GET.get("jahr") or "").strip() if request else ""
    if raw_year.isdigit():
        active_year = int(raw_year)
    cfg = SiteConfig.get_solo()

    if apps.is_installed("cal_kit"):
        try:
            from datetime import datetime, timedelta
            from cal_kit.models import CalendarCategory, CalendarEvent

            now = timezone.now()
            tz = timezone.get_current_timezone()
            public_qs = (
                CalendarEvent.objects.filter(is_public=True)
                .select_related("category", "offering_template")
                .order_by("start_at")
            )
            ev_year_dates = set(public_qs.dates("start_at", "year"))
            event_years = sorted({d.year for d in ev_year_dates} | {now.year})
            if active_year:
                window_start = datetime(active_year, 1, 1, 0, 0, 0, tzinfo=tz)
                window_end = datetime(active_year, 12, 31, 23, 59, 59, tzinfo=tz)
            else:
                window_start = now
                window_end = now + timedelta(days=180)

            reg_counts = _get_event_registration_counts()

            from django.utils.html import strip_tags

            def _ev_payload(ev, s_at, e_at):
                rc = reg_counts.get(str(ev.id), 0)
                mp = ev.max_participants
                desc_plain = " ".join(html.unescape(strip_tags(ev.description or "")).replace("\xa0", " ").split())
                return {
                    "event": ev,
                    "title": ev.title,
                    "start_at": s_at,
                    "end_at": e_at,
                    "is_past": bool(e_at and e_at < now),
                    "all_day": ev.all_day,
                    "location": ev.location,
                    "description": ev.description,
                    "description_plain": desc_plain,
                    "image_url": getattr(ev, "resolved_image_url", ""),
                    "category": ev.category,
                    "instructor_name": ev.instructor_name,
                    "allow_registration": ev.allow_registration,
                    "max_participants": mp,
                    "reg_count": rc,
                    "is_full": bool(mp and rc >= mp),
                    "seats_left": max(0, mp - rc) if mp else None,
                }

            expanded = []
            for ev in public_qs:
                if ev.recurrence_rule == "none":
                    if ev.end_at >= window_start and ev.start_at <= window_end:
                        expanded.append(_ev_payload(ev, ev.start_at, ev.end_at))
                else:
                    for occ_start, occ_end, _occ_title in ev.get_occurrences(window_start, window_end):
                        expanded.append(_ev_payload(ev, occ_start, occ_end))

            expanded.sort(key=lambda item: item["start_at"])

            cat_counts = {}
            uncategorized_count = 0
            for item in expanded:
                cat = item["category"]
                if cat is None:
                    uncategorized_count += 1
                else:
                    if cat.pk not in cat_counts:
                        cat_counts[cat.pk] = {"obj": cat, "count": 0}
                    cat_counts[cat.pk]["count"] += 1

            state_colors = {
                1: "#2563eb",
                2: "#16a34a",
                3: "#d97706",
                4: "#dc2626",
                5: "#7c3aed",
                6: "#0891b2",
                7: "#475569",
            }
            for info in sorted(
                cat_counts.values(),
                key=lambda x: x["obj"].name.lower(),
            ):
                cat = info["obj"]
                categories.append({
                    "key": str(cat.pk),
                    "name": cat.name,
                    "color": state_colors.get(cat.color_state, "#2563eb"),
                    "icon": cat.icon or "bi-calendar-event",
                    "count": info["count"],
                })
            if uncategorized_count:
                categories.append({
                    "key": "allgemein",
                    "name": "Allgemein",
                    "color": "#64748b",
                    "icon": "bi-calendar-event",
                    "count": uncategorized_count,
                })

            if active_calendar == "allgemein":
                filtered = [item for item in expanded if item["category"] is None]
            elif active_calendar.isdigit():
                cat_id = int(active_calendar)
                filtered = [
                    item for item in expanded
                    if item["category"] is not None and item["category"].pk == cat_id
                ]
            else:
                active_calendar = ""
                filtered = expanded

            events = _bundle_event_items(filtered[:80], now=now)

            if getattr(cfg, "events_group_by_category", True):
                groups_map = {}
                for item in events:
                    cat = item["category"]
                    key = str(cat.pk) if cat is not None else "allgemein"
                    if key not in groups_map:
                        groups_map[key] = {
                            "key": key,
                            "name": cat.name if cat is not None else "Allgemein",
                            "color": state_colors.get(cat.color_state, "#2563eb") if cat is not None else "#64748b",
                            "icon": (cat.icon or "bi-calendar-event") if cat is not None else "bi-calendar-event",
                            "items": [],
                        }
                    groups_map[key]["items"].append(item)
                grouped_events = list(groups_map.values())
            elif events:
                grouped_events = [{
                    "key": "all",
                    "name": "Kommende Termine",
                    "color": "#2563eb",
                    "icon": "bi-calendar-event",
                    "items": events,
                }]
        except Exception:
            import logging
            logging.getLogger(__name__).exception("events_list_view failed")
            events = []

    return {
        "events": events,
        "categories": categories,
        "grouped_events": grouped_events,
        "active_calendar": active_calendar,
        "event_years": event_years,
        "active_year": active_year,
        "total_public_events": sum(c["count"] for c in categories),
    }


def _ensure_system_page(slug: str) -> PublicPage:
    titles = {"news": "News", "termine": "Termine", "programm": "Angebote & Programme", "sys-bilder": "Bilder & Galerie"}
    title = titles.get(slug)
    if not title and slug.startswith("programm-") and apps.is_installed("cal_kit"):
        from cal_kit.models import Program
        prog = Program.objects.filter(slug=slug[len("programm-"):]).first()
        title = prog.title if prog else "Programm"
    page, _ = PublicPage.objects.get_or_create(
        slug=slug,
        defaults={
            "title": (title or slug)[:160],
            "is_published": True,
            "show_in_nav": False,
        },
    )
    if not page.blocks.exists():
        if slug == "news":
            PageBlock.objects.create(
                page=page,
                block_type="news_feed",
                col_span=12,
                title="Aktuelles & News",
                config_json={"limit": 18, "style_variant": "card"},
                position=10,
            )
        elif slug == "termine":
            PageBlock.objects.create(
                page=page,
                block_type="upcoming_events",
                col_span=12,
                title="Öffentliche Termine",
                config_json={"limit": 80, "full_list": True, "style_variant": "card"},
                position=10,
            )
        elif slug == "programm":
            has_progs = False
            if apps.is_installed("cal_kit"):
                from cal_kit.models import Program
                has_progs = Program.objects.filter(is_public=True).exists()
            PageBlock.objects.create(
                page=page,
                block_type="program_hub" if has_progs else "annual_program",
                col_span=12,
                title="Angebote & Programme" if has_progs else "",
                config_json={},
                position=10,
            )
        elif slug.startswith("programm-"):
            PageBlock.objects.create(
                page=page,
                block_type="annual_program",
                col_span=12,
                title="",
                config_json={"program_slug": slug[len("programm-"):]},
                position=10,
            )
    return page


def events_list_view(request):
    request._ops_strict_csp = True
    sys_page = _ensure_system_page("termine")
    ctx = _public_base_context(request, page=sys_page)
    ctx["blocks"] = [_resolve_block_data(b, request=request) for b in sys_page.blocks.filter(is_visible=True)]
    return render(request, "site_kit/page.html", ctx)


def resolve_site_shop_url(site_cfg: SiteConfig | None = None) -> str:
    """Return canonical public shop URL for site_kit (home + anchor if shop_mode == 'home', else /shop/)."""
    cfg = site_cfg or SiteConfig.get_solo()
    if getattr(cfg, "shop_mode", "page") == "home":
        anchor = (getattr(cfg, "shop_home_anchor", "") or "").strip().lstrip("#")
        if not anchor:
            home_page = PublicPage.objects.filter(is_home=True, is_published=True).first()
            if home_page:
                first_shop = home_page.blocks.filter(block_type="shop_catalog", is_visible=True).order_by("position", "id").first()
                if first_shop:
                    anchor = (first_shop.resolved_anchor or "").strip().lstrip("#")
        home_url = reverse("site_kit:home")
        return f"{home_url}#{anchor}" if anchor else home_url
    return reverse("site_kit:shop")


def public_shop_page_view(request):
    request._ops_strict_csp = True
    if not apps.is_installed("commerce_kit"):
        raise Http404()
    from commerce_kit.cart import get_cart_summary
    from commerce_kit.models import CommerceSettings, Product, ProductCategory

    scfg = CommerceSettings.get_solo()
    if not scfg.enable_shop:
        raise Http404()

    site_cfg = SiteConfig.get_solo()
    if getattr(site_cfg, "shop_mode", "page") == "home" and request.GET.get("force_page") != "1":
        return redirect(resolve_site_shop_url(site_cfg))

    is_staff_user = bool(request.user.is_authenticated and request.user.is_staff)
    staff_shop_mode = bool(is_staff_user and request.session.get("site_shop_staff_mode"))
    cat_slug = (request.GET.get("shop_kat") or "").strip()
    base_qs = Product.objects.filter(is_active=True).select_related("category")
    if not staff_shop_mode:
        base_qs = base_qs.filter(is_public=True)
    if apps.is_installed("apps.moodsticks"):
        base_qs = base_qs.select_related("mood_profile").prefetch_related("mood_relations__mood")
    cat_qs = ProductCategory.objects.filter(products__in=base_qs).distinct()
    products_list = list(base_qs)
    ctx = _public_base_context(request)
    ctx.update({
        "shop_cfg": scfg,
        "shop_products": products_list,
        "shop_categories": list(cat_qs),
        "shop_active_cat": cat_slug,
        "shop_cart": get_cart_summary(request),
        "shop_client_filter": True,
        "shop_section_anchor": "shop-katalog",
        "shop_is_staff": is_staff_user,
        "shop_staff_mode": staff_shop_mode,
        "shop_show_staff_bar": is_staff_user,
    })
    _enrich_moodsticks_shop_data(ctx, products_list)
    return render(request, "site_kit/shop.html", ctx)


def _enrich_moodsticks_shop_data(target_ctx: dict, products_list: list) -> None:
    if not apps.is_installed("apps.moodsticks"):
        return
    try:
        from django.db.models import Avg, Count
        from apps.moodsticks.models import DiscountCampaign, ProductReview, ShippingRule

        campaign = DiscountCampaign.get_active_campaign()
        promo_shipping = ShippingRule.get_promo_rule()
        p_ids = [p.id for p in products_list]
        ratings_map = {}
        if p_ids:
            for row in (
                ProductReview.objects.filter(product_id__in=p_ids)
                .values("product_id")
                .annotate(avg=Avg("rating"), cnt=Count("id"))
            ):
                ratings_map[row["product_id"]] = (round(float(row["avg"]), 1), row["cnt"])

        has_accessories = False
        for p in products_list:
            prof = getattr(p, "mood_profile", None)
            p.ms_is_promo = bool(getattr(prof, "is_promo", False))
            p.ms_is_accessory = bool(getattr(prof, "is_accessory", False))
            if p.ms_is_accessory:
                has_accessories = True
            avg_cnt = ratings_map.get(p.id)
            p.ms_avg_rating = avg_cnt[0] if avg_cnt else None
            p.ms_rating_count = avg_cnt[1] if avg_cnt else 0
            p.ms_discounted_price = campaign.apply_to_price(p.price_gross) if campaign else None
            p.ms_discount_pct = int(campaign.discount_percentage) if campaign else None

        products_list.sort(key=lambda p: (not p.ms_is_promo, p.ms_is_accessory))
        target_ctx["shop_active_campaign"] = campaign
        target_ctx["shop_promo_shipping"] = promo_shipping
        target_ctx["shop_has_accessories"] = has_accessories
    except Exception:
        pass


@require_POST
def shop_staff_mode_view(request):
    from django.utils.http import url_has_allowed_host_and_scheme

    if not (request.user.is_authenticated and request.user.is_staff):
        return HttpResponse("Nur für Mitarbeiter.", status=403)
    mode = (request.POST.get("mode") or "toggle").strip()
    cur = bool(request.session.get("site_shop_staff_mode"))
    if mode == "on":
        new_val = True
    elif mode == "off":
        new_val = False
    else:
        new_val = not cur
    request.session["site_shop_staff_mode"] = new_val
    request.session.modified = True
    raw_next = (request.POST.get("next") or request.META.get("HTTP_REFERER") or "").strip()
    if raw_next and url_has_allowed_host_and_scheme(raw_next, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(raw_next)
    return redirect(resolve_site_shop_url())


def public_shop_checkout_view(request):
    request._ops_strict_csp = True
    if not apps.is_installed("commerce_kit"):
        raise Http404()
    from commerce_kit.cart import get_cart_summary
    from commerce_kit.models import CommerceSettings, Order

    scfg = CommerceSettings.get_solo()
    if not scfg.enable_shop:
        raise Http404()
    done_num = (request.GET.get("done") or "").strip()
    done_order = Order.objects.filter(order_number=done_num).prefetch_related("items").first() if done_num else None
    ctx = _public_base_context(request)
    ctx.update({
        "shop_cfg": scfg,
        "shop_cart": get_cart_summary(request),
        "done_order": done_order,
    })
    return render(request, "site_kit/shop_checkout.html", ctx)


def event_detail_view(request, pk):
    request._ops_strict_csp = True
    if not apps.is_installed("cal_kit"):
        raise Http404()
    from datetime import timedelta
    from cal_kit.models import CalendarEvent

    qs = CalendarEvent.objects.select_related("category", "offering_template")
    if not (request.user.is_authenticated and request.user.is_staff):
        ev = get_object_or_404(qs, pk=pk, is_public=True)
    else:
        ev = get_object_or_404(qs, pk=pk)

    ctx = _public_base_context(request)
    reg_counts = _get_event_registration_counts()
    rc = reg_counts.get(str(ev.id), 0)
    mp = ev.max_participants
    tpl = ev.offering_template

    raw_ev_desc = (ev.description or "").strip()
    if raw_ev_desc:
        if "<" in raw_ev_desc and ">" in raw_ev_desc:
            ev_desc_html = _sanitize_rich_html(raw_ev_desc)
        else:
            from django.utils.html import escape, linebreaks
            ev_desc_html = linebreaks(escape(raw_ev_desc))
    else:
        ev_desc_html = ""

    tpl_desc_html = ""
    if tpl and (tpl.description or "").strip():
        raw_tpl_desc = tpl.description.strip()
        if raw_tpl_desc != raw_ev_desc:
            if "<" in raw_tpl_desc and ">" in raw_tpl_desc:
                tpl_desc_html = _sanitize_rich_html(raw_tpl_desc)
            else:
                from django.utils.html import escape, linebreaks
                tpl_desc_html = linebreaks(escape(raw_tpl_desc))

    instructor_person_id = None
    if (ev.instructor_ref or "").startswith("person:"):
        raw_pid = ev.instructor_ref.split(":", 1)[1].strip()
        if raw_pid.isdigit():
            instructor_person_id = int(raw_pid)

    upcoming_occurrences = []
    if ev.recurrence_rule != "none":
        now = timezone.now()
        for occ_s, occ_e, _t in ev.get_occurrences(now, now + timedelta(days=180)):
            upcoming_occurrences.append({"start_at": occ_s, "end_at": occ_e})
            if len(upcoming_occurrences) >= 8:
                break

    recap_album = _load_public_recap_album(getattr(ev, "recap_entry_id", None))
    if not recap_album and tpl:
        recap_album = _resolve_offering_recaps([tpl]).get(tpl.id)

    ctx.update({
        "ev": ev,
        "offering": tpl,
        "image_url": getattr(ev, "resolved_image_url", ""),
        "event_desc_html": ev_desc_html,
        "offering_desc_html": tpl_desc_html,
        "fee_amount": ev.fee_amount if ev.fee_amount is not None else (tpl.fee_amount if tpl else None),
        "instructor_person_id": instructor_person_id,
        "reg_count": rc,
        "max_participants": mp,
        "is_past": _is_event_past(ev),
        "is_full": bool(mp and rc >= mp),
        "seats_left": max(0, mp - rc) if mp else None,
        "upcoming_occurrences": upcoming_occurrences,
        "recap_album": recap_album,
    })
    return render(request, "site_kit/event_detail.html", ctx)


def lecturers_list_view(request):
    request._ops_strict_csp = True
    ctx = _public_base_context(request)
    lecturers = []
    if apps.is_installed("domain_kit"):
        try:
            from django.db.models import Q
            from domain_kit.models import Person

            qs = (
                Person.objects.filter(is_public=True)
                .filter(
                    Q(roles__name__icontains="dozent")
                    | Q(roles__name__icontains="referent")
                    | Q(roles__name__icontains="kursleiter")
                    | ~Q(bio="")
                )
                .distinct()
                .prefetch_related("roles")
            )
            lecturers = _resolve_people_with_courses(qs)
        except Exception:
            lecturers = []
    ctx["lecturers"] = lecturers
    return render(request, "site_kit/lecturers_list.html", ctx)


def person_detail_view(request, pk):
    request._ops_strict_csp = True
    ctx = _public_base_context(request)
    if not apps.is_installed("domain_kit"):
        raise Http404("Personenmodul nicht aktiviert.")
    from domain_kit.models import Document, Person

    can_preview = request.user.is_authenticated and (
        getattr(request.user, "is_staff", False)
        or getattr(request.user, "is_superuser", False)
        or _has_site_editor_access(request.user)
    )
    qs = Person.objects.prefetch_related("roles")
    if not can_preview:
        qs = qs.filter(is_public=True)
    person_obj = get_object_or_404(qs, pk=pk)
    # DSGVO: Respektiere ausdrücklich gespeicherte Profil-Privacy-Einstellungen des verknüpften Users
    linked_privacy = None
    if apps.is_installed("auth_kit"):
        try:
            from auth_kit.models import UserProfile
            uid_chk = getattr(person_obj, "user_id", None)
            if uid_chk:
                linked_privacy = UserProfile.objects.filter(user_id=uid_chk, privacy_configured_at__isnull=False).first()
        except Exception:
            linked_privacy = None
    if linked_privacy and not can_preview and not linked_privacy.privacy_public_profile:
        raise Http404("Dieses Profil ist nicht öffentlich freigegeben.")
    resolved = _resolve_people_with_courses([person_obj])
    person = resolved[0]
    if linked_privacy and not can_preview:
        if not linked_privacy.privacy_public_photos:
            person.photo = None
        if linked_privacy.privacy_contact_visibility != "public":
            person.email = ""
            person.phone = ""
            person.mobile = ""
    docs = list(Document.objects.filter(person=person_obj, is_public=True).order_by("-document_date", "-created_at")[:12])

    # Öffentliche Werke des Mitglieds aus Meine-Werke-Collection
    artwork_entries = []
    allow_artworks = True
    if linked_privacy and not can_preview and not linked_privacy.privacy_public_artworks:
        allow_artworks = False
    if allow_artworks and apps.is_installed("list_kit"):
        try:
            from list_kit.models import Collection as ListCollection, Entry as ListEntry
            linked_user = None
            try:
                from django.contrib.auth import get_user_model
                User = get_user_model()
                uid = getattr(person_obj, "user_id", None)
                if uid:
                    linked_user = User.objects.filter(pk=uid).first()
                if not linked_user and person_obj.email:
                    linked_user = User.objects.filter(email=person_obj.email).first()
            except Exception:
                logger.exception("site_kit handled exception")
            if linked_user:
                mw_slug = f"meine-werke-{linked_user.id}"
                col = ListCollection.objects.filter(slug=mw_slug).first()
                if col:
                    artwork_entries = list(
                        ListEntry.objects.filter(
                            collection=col,
                            visibility="public",
                        ).select_related("cover_media_asset").prefetch_related("images").order_by("position", "-created_at")
                    )
        except Exception:
            pass

    ctx.update({
        "person": person,
        "person_docs": docs,
        "artwork_entries": artwork_entries,
        "can_edit_person_view": can_preview,
    })
    return render(request, "site_kit/person_detail.html", ctx)


def _build_program_data(
    year=None,
    cat_id=None,
    instructor_ref=None,
    program_slug=None,
    include_unscheduled=None,
    allow_draft=False,
) -> dict:
    from datetime import datetime, timedelta
    items = []
    categories = []
    instructors = []
    years = []
    program_title = "Jahresprogramm"
    program_obj = None
    unscheduled_count = 0
    effective_include_unscheduled = False
    prog_status = "published"
    now = timezone.now()
    sel_year = int(year) if year and str(year).isdigit() else None

    if not apps.is_installed("cal_kit"):
        return {
            "items": items,
            "categories": categories,
            "instructors": instructors,
            "years": years,
            "year": sel_year or now.year,
            "program_title": program_title,
            "program_obj": None,
            "program_description": "",
            "program_status": prog_status,
            "unscheduled_count": 0,
            "include_unscheduled": False,
        }

    try:
        from cal_kit.models import CalendarCategory, CalendarEvent, OfferingTemplate, Program
        from cal_kit.services import get_cal_profile_labels

        program_title = get_cal_profile_labels().get("program_title") or "Jahresprogramm"
        if program_slug == "__all__":
            program_obj = None
        elif program_slug:
            prog_qs = Program.objects.filter(slug=program_slug)
            if not allow_draft:
                prog_qs = prog_qs.filter(is_public=True)
            program_obj = prog_qs.first()
            if not program_obj:
                return {
                    "items": [],
                    "categories": [],
                    "instructors": [],
                    "years": [now.year],
                    "year": sel_year or now.year,
                    "program_title": program_title,
                    "program_obj": None,
                    "program_description": "",
                    "program_status": prog_status,
                    "unscheduled_count": 0,
                    "include_unscheduled": False,
                    "not_found": True,
                }
            program_title = program_obj.title
            prog_status = getattr(program_obj, "status", "published") or ("published" if program_obj.is_public else "draft")
        else:
            program_obj = (
                Program.objects.filter(slug="jahresprogramm", is_public=True).first()
                or Program.objects.filter(is_public=True).order_by("position", "id").first()
            )
            if program_obj:
                program_title = program_obj.title
                prog_status = getattr(program_obj, "status", "published") or ("published" if program_obj.is_public else "draft")

        categories = list(CalendarCategory.objects.filter(is_public_default=True).order_by("name").values("id", "name"))
        if not categories:
            categories = list(CalendarCategory.objects.filter(is_shared=True).order_by("name").values("id", "name"))

        people_map = {}
        if apps.is_installed("domain_kit"):
            from domain_kit.models import Person
            for p in Person.objects.all():
                people_map[f"person:{p.id}"] = p

        reg_counts = _get_event_registration_counts()

        base_qs = OfferingTemplate.objects.filter(show_in_program=True, is_active=True)
        if program_slug == "__all__":
            from django.db.models import Q as _Q
            base_qs = base_qs.filter(_Q(program__is_public=True) | _Q(program__isnull=True))
        elif program_obj:
            if program_obj.slug == "jahresprogramm":
                from django.db.models import Q as _Q
                base_qs = base_qs.filter(_Q(program=program_obj) | _Q(program__isnull=True))
            else:
                base_qs = base_qs.filter(program=program_obj)
        else:
            base_qs = base_qs.filter(program__isnull=True)

        ev_years = set(CalendarEvent.objects.filter(is_public=True, offering_template__in=base_qs).dates("start_at", "year"))
        years = sorted({d.year for d in ev_years} | {now.year}, reverse=True)

        if include_unscheduled is not None:
            effective_include_unscheduled = bool(include_unscheduled)
        else:
            effective_include_unscheduled = True

        qs = base_qs.select_related("category").order_by("position", "title", "id")
        if cat_id and str(cat_id).isdigit():
            qs = qs.filter(category_id=int(cat_id))
        if instructor_ref:
            qs = qs.filter(instructor_ref=instructor_ref)

        seen_instructors = {}
        for tpl in base_qs.order_by("instructor_name"):
            if tpl.instructor_ref and tpl.instructor_name and tpl.instructor_ref not in seen_instructors:
                seen_instructors[tpl.instructor_ref] = tpl.instructor_name
        instructors = [{"ref": k, "name": v} for k, v in seen_instructors.items()]

        for tpl in qs:
            try:
                ev_qs = tpl.events.filter(is_public=True).order_by("start_at")
                if sel_year:
                    ev_qs = ev_qs.filter(start_at__year=sel_year)
                ev_rows = []
                for ev in ev_qs:
                    cnt = reg_counts.get(str(ev.id), 0)
                    date_range_label = ""
                    effective_end = ev.end_at
                    if getattr(ev, "recurrence_rule", "none") == "custom" and isinstance(getattr(ev, "custom_dates_json", None), list) and len(ev.custom_dates_json) > 1:
                        parsed_days = []
                        for cd in ev.custom_dates_json:
                            if isinstance(cd, dict) and cd.get("date"):
                                try:
                                    parsed_days.append(datetime.strptime(str(cd["date"])[:10], "%Y-%m-%d").date())
                                except ValueError:
                                    pass
                        if len(parsed_days) > 1:
                            parsed_days.sort()
                            if len(parsed_days) >= 5:
                                date_range_label = f"{parsed_days[0]:%d.%m.} – {parsed_days[-1]:%d.%m.%Y} ({len(parsed_days)} Kurstage)"
                            else:
                                date_range_label = " · ".join(d.strftime("%d.%m.") for d in parsed_days[:-1]) + f" & {parsed_days[-1]:%d.%m.%Y} ({len(parsed_days)} Kurstage)"
                            if parsed_days[-1] >= timezone.localdate(now):
                                effective_end = now + timedelta(hours=1)
                    elif getattr(ev, "recurrence_rule", "none") == "daily" and getattr(ev, "recurrence_until", None):
                        s_d = timezone.localtime(ev.start_at).date()
                        days_cnt = (ev.recurrence_until - s_d).days + 1
                        if days_cnt >= 2:
                            date_range_label = f"{s_d:%d.%m.} – {ev.recurrence_until:%d.%m.%Y} ({days_cnt} Tage)"
                            if ev.recurrence_until >= timezone.localdate(now):
                                effective_end = now + timedelta(hours=1)
                    is_past = effective_end < now
                    is_full = bool(ev.max_participants and cnt >= ev.max_participants)
                    ev_rows.append({
                        "event": ev,
                        "reg_count": cnt,
                        "is_past": is_past,
                        "is_full": is_full,
                        "date_range_label": date_range_label,
                        "can_register": bool(ev.allow_registration and not is_past and not is_full),
                        "can_waitlist": bool(ev.allow_registration and not is_past and is_full),
                    })

                if not ev_rows:
                    if sel_year and tpl.events.filter(is_public=True).exists():
                        continue  # Termine nur in anderem Jahr -> gehoert nicht in dieses Jahr
                    if sel_year and sel_year < now.year:
                        continue  # Planung nicht in vergangenen Jahren
                    unscheduled_count += 1
                    if not effective_include_unscheduled:
                        continue

                inst_person = people_map.get(tpl.instructor_ref)
                resp_person = people_map.get(tpl.responsible_ref)
                raw_d = (tpl.description or "").strip()
                if raw_d:
                    if "<" in raw_d and ">" in raw_d:
                        d_html = _sanitize_rich_html(raw_d)
                    else:
                        from django.utils.html import escape, linebreaks
                        d_html = linebreaks(escape(raw_d))
                    from django.utils.html import strip_tags
                    d_plain = re.sub(r"<br\s*/?>|</(?:p|div|li|h[1-6])>", "\n", raw_d, flags=re.I)
                    d_plain = html.unescape(strip_tags(d_plain)).replace("\xa0", " ")
                    d_plain = re.sub(r"[ \t]+", " ", d_plain)
                    d_plain = re.sub(r"\n{3,}", "\n\n", d_plain).strip()
                else:
                    d_html = ""
                    d_plain = ""
                items.append({
                    "offering": tpl,
                    "description_html": d_html,
                    "description_text": d_plain,
                    "events": ev_rows,
                    "instructor_person": inst_person if (inst_person and inst_person.is_public) else None,
                    "responsible_person": resp_person,
                })
            except Exception:
                logger.exception("Jahresprogramm: Angebot %s konnte nicht aufbereitet werden", getattr(tpl, "pk", None))
                continue
    except Exception:
        logger.exception("Jahresprogramm konnte nicht aufgebaut werden")

    if items:
        recap_map = _resolve_offering_recaps([it["offering"] for it in items])
        for it in items:
            it["recap"] = recap_map.get(it["offering"].id)

    program_recap = _resolve_program_recap(program_obj, items)

    return {
        "items": items,
        "program_recap": program_recap,
        "categories": categories,
        "instructors": instructors,
        "years": years,
        "year": sel_year or "all",
        "program_title": program_title,
        "program_title_has_year": bool(re.search(r"\b20\d{2}\b", program_title or "")),
        "program_obj": program_obj,
        "program_description": program_obj.description if program_obj else "",
        "program_status": prog_status,
        "unscheduled_count": unscheduled_count,
        "include_unscheduled": effective_include_unscheduled,
    }


@login_required
def offering_preview_view(request, pk):
    if not apps.is_installed("cal_kit"):
        raise Http404("cal_kit ist nicht installiert.")
    from cal_kit.models import OfferingTemplate

    tpl = get_object_or_404(OfferingTemplate.objects.select_related("category"), pk=pk)
    can_view = _has_site_editor_access(request.user) or tpl.user_id == request.user.id
    if not can_view:
        try:
            from cal_kit.views import _can_write_calendar
            can_view = _can_write_calendar(request.user)
        except Exception:
            can_view = False
    if not can_view:
        return HttpResponseForbidden("Kein Zugriff auf die Vorschau.")

    sys_page = PublicPage.objects.filter(slug="programm").first()
    ctx = _public_base_context(request, page=sys_page)
    now = timezone.now()
    reg_counts = _get_event_registration_counts()
    people_map = {}
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Person
            for p in Person.objects.all():
                people_map[f"person:{p.id}"] = p
        except Exception:
            pass

    ev_rows = []
    for ev in tpl.events.filter(is_public=True).order_by("start_at"):
        cnt = reg_counts.get(str(ev.id), 0)
        is_past = ev.end_at < now
        is_full = bool(ev.max_participants and cnt >= ev.max_participants)
        ev_rows.append({
            "event": ev,
            "reg_count": cnt,
            "is_past": is_past,
            "is_full": is_full,
            "can_register": bool(ev.allow_registration and not is_past and not is_full),
            "can_waitlist": bool(ev.allow_registration and not is_past and is_full),
        })

    inst_person = people_map.get(tpl.instructor_ref)
    resp_person = people_map.get(tpl.responsible_ref)
    raw_d = (tpl.description or "").strip()
    if raw_d:
        if "<" in raw_d and ">" in raw_d:
            d_html = _sanitize_rich_html(raw_d)
        else:
            from django.utils.html import escape, linebreaks
            d_html = linebreaks(escape(raw_d))
    else:
        d_html = ""

    ctx.update({
        "preview_offering": tpl,
        "program_items": [{
            "offering": tpl,
            "description_html": d_html,
            "events": ev_rows,
            "instructor_person": inst_person if (inst_person and inst_person.is_public) else None,
            "responsible_person": resp_person,
        }],
    })
    return render(request, "site_kit/offering_preview.html", ctx)


def _build_program_hub_data() -> dict:
    if not apps.is_installed("cal_kit"):
        return {
            "featured_programs": [],
            "browse_programs": [],
            "hub_layout": "cards_large",
            "standard_count": 0,
            "upcoming_total": 0,
        }
    from cal_kit.models import CalendarEvent, OfferingTemplate, Program

    now = timezone.now()
    progs = list(Program.objects.filter(is_public=True).order_by("position", "title", "id"))
    featured_programs = []
    browse_programs = []
    for p in progs:
        off_qs = OfferingTemplate.objects.filter(program=p, is_active=True, show_in_program=True)
        ev_list = list(
            CalendarEvent.objects.filter(
                offering_template__program=p,
                offering_template__is_active=True,
                is_public=True,
                end_at__gte=now,
            )
            .order_by("start_at")[:3]
        )
        entry = {
            "program": p,
            "offering_count": off_qs.count(),
            "upcoming_events": ev_list,
            "recap": _resolve_program_recap(p, None),
            "url": reverse("site_kit:program_detail", args=[p.slug]),
        }
        if p.is_featured:
            featured_programs.append(entry)
        else:
            browse_programs.append(entry)

    standard_count = OfferingTemplate.objects.filter(
        program__isnull=True, is_active=True, show_in_program=True
    ).count()
    upcoming_total = CalendarEvent.objects.filter(is_public=True, end_at__gte=now).count()
    cfg = SiteConfig.get_solo()
    return {
        "featured_programs": featured_programs,
        "browse_programs": browse_programs,
        "hub_layout": getattr(cfg, "program_hub_layout", "cards_large") or "cards_large",
        "standard_count": standard_count,
        "upcoming_total": upcoming_total,
    }


def _render_program_hub(request):
    sys_page = _ensure_system_page("programm")
    ctx = _public_base_context(request, page=sys_page)
    ctx.update(_build_program_hub_data())
    return render(request, "site_kit/program_hub.html", ctx)


def program_standard_view(request):
    if apps.is_installed("cal_kit"):
        from cal_kit.models import Program
        jp = Program.objects.filter(slug="jahresprogramm", is_public=True).first()
        if jp:
            return redirect("site_kit:program_detail", program_slug=jp.slug)
    return annual_program_view(request, program_slug=None, force_standard=True)


def annual_program_view(request, program_slug=None, force_standard=False):
    request._ops_strict_csp = True
    if not _site_feature_enabled("programs"):
        raise Http404("Programme sind deaktiviert.")
    can_preview_draft = bool(request.user.is_authenticated and _has_site_editor_access(request.user))
    if not force_standard:
        if program_slug:
            if not apps.is_installed("cal_kit"):
                raise Http404()
            from cal_kit.models import Program
            p_qs = Program.objects.filter(slug=program_slug)
            if not can_preview_draft:
                p_qs = p_qs.filter(is_public=True)
            if not p_qs.exists():
                raise Http404()
            sys_page = _ensure_system_page(f"programm-{program_slug}")
        else:
            sys_page = _ensure_system_page("programm")
            if apps.is_installed("cal_kit"):
                from cal_kit.models import Program
                if (
                    Program.objects.filter(is_public=True).exists()
                    and sys_page.blocks.filter(block_type="annual_program").exists()
                    and not sys_page.blocks.filter(block_type="program_hub").exists()
                    and sys_page.blocks.count() == 1
                ):
                    sys_page.blocks.filter(block_type="annual_program").update(
                        block_type="program_hub", title="Angebote & Programme"
                    )
        ctx = _public_base_context(request, page=sys_page)
        ctx["blocks"] = [_resolve_block_data(b, request=request) for b in sys_page.blocks.filter(is_visible=True)]
        return render(request, "site_kit/page.html", ctx)
    year = (request.GET.get("jahr") or "").strip()
    cat_id = (request.GET.get("kategorie") or "").strip()
    inst_ref = (request.GET.get("dozent") or "").strip()
    raw_plan = (request.GET.get("planung") or "").strip()
    inc_unsched = True if raw_plan == "1" else (False if raw_plan == "0" else None)
    prog = _build_program_data(
        year=year or None,
        cat_id=cat_id or None,
        instructor_ref=inst_ref or None,
        program_slug=program_slug,
        include_unscheduled=inc_unsched,
        allow_draft=can_preview_draft,
    )
    if prog.get("not_found"):
        raise Http404()
    page_slug = f"programm-{program_slug}" if program_slug else "programm"
    sys_page = PublicPage.objects.filter(slug=page_slug).first()
    ctx = _public_base_context(request, page=sys_page)
    ctx["extra_blocks"] = [_resolve_block_data(b) for b in sys_page.blocks.filter(is_visible=True)] if sys_page else []
    ctx.update({
        "program_items": prog["items"],
        "program_recap": prog.get("program_recap"),
        "program_categories": prog["categories"],
        "program_instructors": prog["instructors"],
        "program_years": prog["years"],
        "active_year": prog["year"],
        "active_category": cat_id,
        "active_instructor": inst_ref,
        "program_title": prog["program_title"],
        "program_title_has_year": prog.get("program_title_has_year", False),
        "program_obj": prog.get("program_obj"),
        "program_description": prog.get("program_description", ""),
        "program_status": prog.get("program_status", "published"),
        "unscheduled_count": prog.get("unscheduled_count", 0),
        "include_unscheduled": prog.get("include_unscheduled", False),
        "program_slug": program_slug or "",
    })
    return render(request, "site_kit/annual_program.html", ctx)


PROGRAM_PRINT_LAYOUTS = (
    "magazine",
    "compact",
    "poster",
    "booklet_a5",
    "fold_a5",
    "fold_din_wickel",
    "fold_din_zickzack",
)

# A4-Querformat Faltvorlagen: exakt 2 Blaetter (Vorderseite / Rueckseite),
# je Blatt Liste aus (logische Seitennummer, Spaltenbreite in mm).
FOLD_SPECS = {
    "fold_a5": {
        "panels": 4,
        "sheets": [[(4, 148.5), (1, 148.5)], [(2, 148.5), (3, 148.5)]],
    },
    "fold_din_wickel": {
        "panels": 6,
        "sheets": [[(5, 97), (6, 100), (1, 100)], [(2, 100), (3, 100), (4, 97)]],
    },
    "fold_din_zickzack": {
        "panels": 6,
        "sheets": [[(5, 99), (6, 99), (1, 99)], [(2, 99), (3, 99), (4, 99)]],
    },
}


def _estimate_item_height_mm(it: dict, width_mm: float, show_images: bool = False, image_pos: str = "left") -> float:
    has_img = bool(show_images and getattr(it.get("offering"), "resolved_image_url", ""))
    eff_w = max(45.0, width_mm - (28.0 if (has_img and image_pos != "top") else 0.0))
    cpl = max(18, int(eff_w * 0.58))
    desc = (it.get("description_text") or "")[:180]
    lines = max(1, (len(desc) + cpl - 1) // cpl) if desc else 0
    img_h = 26.0 if (has_img and image_pos == "top") else (4.0 if has_img else 0.0)
    return 16.0 + img_h + 3.4 * lines + 3.8 * len(it.get("events") or [])


def _build_fold_sheets(grouped_categories: list, print_cfg: dict) -> list:
    spec = FOLD_SPECS.get(print_cfg.get("layout"))
    if not spec:
        return []
    n = spec["panels"]
    m_top = int(print_cfg.get("margin_top_mm") or 10)
    m_bot = int(print_cfg.get("margin_bottom_mm") or 10)
    cap = max(80.0, 210.0 - m_top - m_bot - 6.0)
    widths = {num: w for sheet in spec["sheets"] for num, w in sheet}
    panels = {i: [] for i in range(1, n + 1)}
    used = {i: 0.0 for i in range(1, n + 1)}
    used[1] = 80.0 if print_cfg.get("cover_image_url") else 44.0  # Titelkopf (+ Titelbild) auf S. 1
    used[n] = 32.0  # Reserve Kontakt/Bedingungen auf letzter Seite
    show_imgs = bool(print_cfg.get("show_images", True))
    img_pos = print_cfg.get("image_position") or "left"
    break_cat = bool(print_cfg.get("break_before_categories"))
    break_ids = set(str(x) for x in print_cfg.get("break_before_offering_ids") or [])
    seq = []
    for grp in grouped_categories:
        if print_cfg.get("group_by_category"):
            seq.append({"kind": "cat", "name": grp["name"], "force": break_cat and bool(seq)})
        for it in grp["items"]:
            seq.append({"kind": "item", "item": it, "force": str(it["offering"].id) in break_ids})
    cur = 1
    for idx, entry in enumerate(seq):
        if entry["kind"] == "cat":
            nxt_h = (
                _estimate_item_height_mm(seq[idx + 1]["item"], widths[cur], show_imgs, img_pos)
                if idx + 1 < len(seq) and seq[idx + 1]["kind"] == "item"
                else 0.0
            )
            h = 8.5 + nxt_h
        else:
            h = _estimate_item_height_mm(entry["item"], widths[cur], show_imgs, img_pos)
        if panels[cur] and (entry["force"] or used[cur] + h > cap):
            cur = min(cur + 1, n)
        panels[cur].append(entry)
        used[cur] += 8.5 if entry["kind"] == "cat" else _estimate_item_height_mm(entry["item"], widths[cur], show_imgs, img_pos)
    if print_cfg.get("booklet_print_mode") == "simplex":
        if n == 4:
            sheet_spec = [[(1, 148.5), (2, 148.5)], [(3, 148.5), (4, 148.5)]]
        elif print_cfg.get("layout") == "fold_din_wickel":
            sheet_spec = [[(1, 100), (2, 100), (3, 97)], [(4, 97), (5, 100), (6, 100)]]
        else:
            sheet_spec = [[(1, 99), (2, 99), (3, 99)], [(4, 99), (5, 99), (6, 99)]]
    else:
        sheet_spec = spec["sheets"]
    return [
        [
            {"num": num, "width": w, "entries": panels[num], "is_first": num == 1, "is_last": num == n}
            for num, w in sheet
        ]
        for sheet in sheet_spec
    ]


def _build_booklet_sheets(grouped_categories: list, print_cfg: dict) -> list:
    if print_cfg.get("layout") != "booklet_a5":
        return []
    pages = []
    if print_cfg.get("show_cover", True):
        pages.append({"kind": "cover"})
    flat_items = [it for grp in grouped_categories for it in grp["items"]]
    if print_cfg.get("show_toc", True) and flat_items:
        pages.append({"kind": "toc"})
    for grp in grouped_categories:
        for it in grp["items"]:
            pages.append({"kind": "item", "item": it, "cat_name": grp["name"]})
    has_terms = bool(print_cfg.get("show_terms"))
    has_about = bool(print_cfg.get("show_about"))
    if has_terms and has_about:
        pages.append({"kind": "terms"})
        back_page = {"kind": "about"}
    elif has_terms:
        back_page = {"kind": "terms"}
    elif has_about:
        back_page = {"kind": "about"}
    else:
        back_page = None

    mode = print_cfg.get("booklet_print_mode") or "duplex"
    if mode == "duplex":
        total = len(pages) + (1 if back_page else 0)
        target = max(4, ((total + 3) // 4) * 4)
        pad = target - total
        full = list(pages) + [{"kind": "blank"} for _ in range(pad)]
        if back_page:
            full.append(back_page)
        n = len(full)
        sheets = []
        for k in range(n // 4):
            # Vorderseite [N - 2k | 1 + 2k], Rueckseite [2 + 2k | N - 1 - 2k]
            l1, r1 = n - 2 * k, 1 + 2 * k
            l2, r2 = 2 + 2 * k, n - 1 - 2 * k
            sheets.append([
                {"num": l1, "width": 148.5, "page": full[l1 - 1]},
                {"num": r1, "width": 148.5, "page": full[r1 - 1]},
            ])
            sheets.append([
                {"num": l2, "width": 148.5, "page": full[l2 - 1]},
                {"num": r2, "width": 148.5, "page": full[r2 - 1]},
            ])
        return sheets

    # Simplex: fortlaufend [1 | 2], [3 | 4], ...
    full = list(pages)
    if back_page:
        full.append(back_page)
    if not full:
        full = [{"kind": "blank"}, {"kind": "blank"}]
    elif len(full) % 2 == 1:
        full.append({"kind": "blank"})
    sheets = []
    for i in range(0, len(full), 2):
        sheets.append([
            {"num": i + 1, "width": 148.5, "page": full[i]},
            {"num": i + 2, "width": 148.5, "page": full[i + 1]},
        ])
    return sheets


DEFAULT_PROGRAM_PRINT_CONFIG = {
    "layout": "magazine",        # magazine | compact | poster | fold_a5 | fold_din_wickel | fold_din_zickzack (booklet = Alias fold_a5)
    "cover_style": "gallery",    # gallery | hero_band
    "color_scheme": "brand",     # brand | editorial | warm | bw
    "font_scale": "normal",      # compact | normal | large
    "margins": "normal",         # normal | narrow
    "show_cover": True,
    "show_toc": True,
    "show_images": True,
    "image_position": "left",    # left | right | alternate | top
    "show_description": "full",  # full | short | off
    "show_events": True,
    "show_prices": True,
    "show_instructor": True,
    "show_notes": True,
    "show_contact": True,
    "show_qr": True,
    "show_about": True,
    "show_terms": True,
    "show_terms_online": True,
    "group_by_category": True,
    "cover_image_url": "",
    "cover_motto": "",
    "foreword_title": "Herzlich willkommen",
    "foreword_text": "",
    "cover_subtitle": "",
    "terms_general": "",
    "terms_registration": "",
    "terms_contacts": "",
    "terms_bank": "",
    "hidden_offering_ids": [],
    "break_avoid_inside": True,
    "break_before_categories": False,
    "break_before_offering_ids": [],
    "fold_marks": True,
    "safe_margin_mm": "6",
    "margin_top_mm": "10",
    "margin_bottom_mm": "10",
    "booklet_print_mode": "duplex",      # duplex | simplex (fuer booklet_a5)
    "cover_address_mode": "branding",   # branding | custom | none
    "cover_address_text": "",
}


def _collect_program_contacts(items: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for it in items or []:
        p = it.get("responsible_person")
        o = it.get("offering")
        name = (getattr(o, "responsible_name", "") or (p.full_name if p else "")).strip()
        phone = (getattr(p, "phone", "") or "").strip() if p else ""
        email = (getattr(p, "email", "") or "").strip() if p else ""
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append({"name": name, "phone": phone, "email": email})
    return out


def _get_program_print_config(site_cfg: SiteConfig, program_slug: str = "") -> dict:
    raw = getattr(site_cfg, "program_print_config_json", None)
    cfg = dict(DEFAULT_PROGRAM_PRINT_CONFIG)
    if isinstance(raw, dict):
        for k, default_v in DEFAULT_PROGRAM_PRINT_CONFIG.items():
            if k in raw:
                val = raw[k]
                if isinstance(default_v, bool):
                    cfg[k] = bool(val)
                elif isinstance(default_v, list):
                    cfg[k] = [str(x) for x in val] if isinstance(val, list) else []
                else:
                    cfg[k] = str(val) if val is not None else default_v
        # Per-program override (empty strings inherit global default!)
        slug_key = (program_slug or "").strip()
        overrides = raw.get("program_overrides") if isinstance(raw.get("program_overrides"), dict) else {}
        ov = overrides.get(slug_key) if slug_key and isinstance(overrides.get(slug_key), dict) else None
        if ov:
            for k, default_v in DEFAULT_PROGRAM_PRINT_CONFIG.items():
                if k not in ov:
                    continue
                val = ov[k]
                if isinstance(default_v, bool):
                    cfg[k] = bool(val)
                elif isinstance(default_v, list):
                    cfg[k] = [str(x) for x in val] if isinstance(val, list) else []
                else:
                    sval = str(val) if val is not None else ""
                    if sval.strip():
                        cfg[k] = sval
    if cfg["layout"] == "booklet":
        cfg["layout"] = "fold_a5"
    if cfg["layout"] not in PROGRAM_PRINT_LAYOUTS:
        cfg["layout"] = "magazine"
    try:
        cfg["safe_margin_mm"] = str(max(6, min(20, int(float(cfg.get("safe_margin_mm") or 6)))))
    except (TypeError, ValueError):
        cfg["safe_margin_mm"] = "6"
    for mkey in ("margin_top_mm", "margin_bottom_mm"):
        try:
            cfg[mkey] = str(max(6, min(35, int(float(cfg.get(mkey) or 10)))))
        except (TypeError, ValueError):
            cfg[mkey] = "10"
    if cfg.get("booklet_print_mode") not in ("duplex", "simplex"):
        cfg["booklet_print_mode"] = "duplex"
    if cfg["cover_style"] not in ("gallery", "hero_band"):
        cfg["cover_style"] = "gallery"
    if cfg["color_scheme"] not in ("brand", "editorial", "warm", "bw"):
        cfg["color_scheme"] = "brand"
    if cfg["font_scale"] not in ("compact", "normal", "large"):
        cfg["font_scale"] = "normal"
    if cfg["margins"] not in ("normal", "narrow"):
        cfg["margins"] = "normal"
    if cfg["show_description"] not in ("full", "short", "off"):
        cfg["show_description"] = "full"
    if cfg.get("image_position") not in ("left", "right", "alternate", "top"):
        cfg["image_position"] = "left"
    return cfg


def _build_program_print_context(request, program_slug=None, *, studio_mode: bool = False):
    ctx = _public_base_context(request)
    year = (request.GET.get("jahr") or "").strip()
    cat_id = (request.GET.get("kategorie") or "").strip()
    inst_ref = (request.GET.get("dozent") or "").strip()
    raw_plan = (request.GET.get("planung") or "").strip()
    inc_unsched = True if raw_plan == "1" else (False if raw_plan == "0" else None)
    allow_draft = bool(studio_mode or (request.user.is_authenticated and _has_site_editor_access(request.user)))
    prog = _build_program_data(
        year=year or None,
        cat_id=cat_id or None,
        instructor_ref=inst_ref or None,
        program_slug=program_slug,
        include_unscheduled=inc_unsched,
        allow_draft=allow_draft,
    )
    if prog.get("not_found"):
        raise Http404()

    print_cfg = _get_program_print_config(ctx["site_cfg"], program_slug=program_slug or "")
    hidden_ids = set(str(x) for x in print_cfg.get("hidden_offering_ids", []))

    all_items = prog["items"]
    visible_items = [it for it in all_items if str(it["offering"].id) not in hidden_ids]
    auto_contacts = _collect_program_contacts(all_items)

    # Group items by category for structured magazine layout
    grouped_map = {}
    for it in (all_items if studio_mode else visible_items):
        cat = getattr(it["offering"], "category", None)
        cname = cat.name if cat else "Weitere Angebote"
        grouped_map.setdefault(cname, []).append(it)
    grouped_categories = [{"name": k, "items": v} for k, v in grouped_map.items()]

    try:
        from design_studio.branding import get_branding_context
        branding = get_branding_context("pdf")
    except Exception:
        branding = {
            "org_name": ctx["site_cfg"].site_name,
            "tagline": ctx["site_cfg"].tagline,
            "primary_color": "#2563eb",
            "logo_url": ctx["site_cfg"].resolved_logo_url,
            "email": ctx["site_cfg"].contact_email,
            "website": "",
            "phone": "",
            "address": "",
            "about_short": "",
            "press_contact": "",
            "footer_text": ctx["site_cfg"].footer_text,
            "channel": {"show_logo": True, "show_letterhead": True, "use_brand_color": True, "show_footer": True},
        }

    # Available programs for switcher in studio
    available_programs = []
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import Program
            p_qs = Program.objects.exclude(status="archived") if allow_draft else Program.objects.filter(is_public=True)
            available_programs = list(p_qs.order_by("position", "title"))
        except Exception:
            pass

    base_url = request.build_absolute_uri("/").rstrip("/")
    program_public_url = (
        request.build_absolute_uri(reverse("site_kit:program_detail", kwargs={"program_slug": program_slug}))
        if program_slug
        else request.build_absolute_uri(reverse("site_kit:annual_program"))
    )
    direct_pdf_url = (
        reverse("site_kit:program_detail_pdf", kwargs={"program_slug": program_slug})
        if program_slug
        else reverse("site_kit:annual_program_pdf")
    )
    q_parts = ["format=pdf"]
    if year:
        q_parts.append(f"jahr={year}")
    if cat_id:
        q_parts.append(f"kategorie={cat_id}")
    if inst_ref:
        q_parts.append(f"dozent={inst_ref}")
    direct_pdf_url = f"{direct_pdf_url}?{'&'.join(q_parts)}"

    studio_url = (
        reverse("site_kit:program_detail_print_studio", kwargs={"program_slug": program_slug})
        if program_slug
        else reverse("site_kit:program_print_studio")
    )
    if year:
        studio_url = f"{studio_url}?jahr={year}"

    terms_url = (
        reverse("site_kit:program_detail_terms", kwargs={"program_slug": program_slug})
        if program_slug
        else reverse("site_kit:program_terms")
    )

    has_terms = bool(
        print_cfg.get("terms_general")
        or print_cfg.get("terms_registration")
        or print_cfg.get("terms_contacts")
        or print_cfg.get("terms_bank")
        or auto_contacts
    )

    raw_pt = (prog.get("program_title") or "Jahresprogramm").strip()
    yr_m = re.search(r"\b(20\d{2})\b", raw_pt)
    if yr_m:
        program_display_year = yr_m.group(1)
        program_title_base = re.sub(r"\s*\b" + program_display_year + r"\b\s*", " ", raw_pt).strip(" –-:") or raw_pt
    else:
        program_display_year = str(prog["year"])
        program_title_base = raw_pt

    ctx.update({
        "program_items": all_items if studio_mode else visible_items,
        "all_program_items": all_items,
        "grouped_categories": grouped_categories,
        "program_categories": prog["categories"],
        "program_years": prog["years"],
        "active_year": prog["year"],
        "active_category": cat_id,
        "program_title": prog["program_title"],
        "program_title_has_year": prog.get("program_title_has_year", False),
        "program_title_base": program_title_base,
        "program_display_year": program_display_year,
        "program_description": prog.get("program_description", ""),
        "program_slug": program_slug or "",
        "available_programs": available_programs,
        "branding": branding,
        "print_cfg": print_cfg,
        "is_fold": print_cfg["layout"] in FOLD_SPECS,
        "is_booklet": print_cfg["layout"] == "booklet_a5",
        "is_landscape_sheet": print_cfg["layout"] in FOLD_SPECS or print_cfg["layout"] == "booklet_a5",
        "fold_sheets": _build_fold_sheets(grouped_categories, print_cfg),
        "booklet_sheets": _build_booklet_sheets(grouped_categories, print_cfg),
        "break_offering_ids": set(str(x) for x in print_cfg.get("break_before_offering_ids") or []),
        "print_cfg_json": json.dumps(print_cfg, ensure_ascii=False),
        "auto_contacts": auto_contacts,
        "has_terms": has_terms,
        "terms_url": terms_url,
        "studio_mode": studio_mode,
        "can_open_studio": _has_site_editor_access(request.user),
        "studio_url": studio_url,
        "direct_pdf_url": direct_pdf_url,
        "program_public_url": program_public_url,
        "base_public_url": base_url,
    })
    return ctx


def program_terms_view(request, program_slug=None):
    request._ops_strict_csp = True
    ctx = _build_program_print_context(request, program_slug=program_slug, studio_mode=False)
    return render(request, "site_kit/program_terms.html", ctx)


@_editor_required
def program_print_studio_view(request, program_slug=None):
    if request.method == "POST":
        cfg = SiteConfig.get_solo()
        try:
            payload = json.loads(request.body.decode("utf-8")) if request.content_type and "json" in request.content_type else None
        except Exception:
            payload = None
        if payload is None:
            raw_str = (request.POST.get("print_config_json") or "").strip()
            try:
                payload = json.loads(raw_str) if raw_str else {}
            except Exception:
                payload = {}

        save_scope = (payload.get("_save_scope") or ("program" if program_slug else "global")).strip() if isinstance(payload, dict) else "global"
        raw_existing = dict(cfg.program_print_config_json) if isinstance(cfg.program_print_config_json, dict) else {}
        clean_block = {}
        if isinstance(payload, dict):
            for k, default_v in DEFAULT_PROGRAM_PRINT_CONFIG.items():
                if k in payload:
                    v = payload[k]
                    if isinstance(default_v, bool):
                        clean_block[k] = bool(v)
                    elif isinstance(default_v, list):
                        clean_block[k] = [str(x) for x in v] if isinstance(v, list) else []
                    else:
                        clean_block[k] = str(v)[:3000] if v is not None else default_v

        if save_scope == "program" and program_slug:
            overrides = dict(raw_existing.get("program_overrides") or {}) if isinstance(raw_existing.get("program_overrides"), dict) else {}
            overrides[program_slug] = clean_block
            raw_existing["program_overrides"] = overrides
            cfg.program_print_config_json = raw_existing
        else:
            existing_overrides = raw_existing.get("program_overrides") if isinstance(raw_existing.get("program_overrides"), dict) else {}
            merged = dict(DEFAULT_PROGRAM_PRINT_CONFIG)
            merged.update(clean_block)
            if existing_overrides:
                merged["program_overrides"] = existing_overrides
            cfg.program_print_config_json = merged

        cfg.save(update_fields=["program_print_config_json"])
        if request.content_type and "json" in request.content_type:
            return JsonResponse({"ok": True, "scope": save_scope})
        messages.success(request, "Broschüren- & Teilnahmebedingungen gespeichert.")
        return redirect(request.get_full_path())

    if not program_slug and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import Program
            dp = (
                Program.objects.filter(slug="jahresprogramm", is_public=True).first()
                or Program.objects.filter(is_public=True).order_by("position", "id").first()
            )
        except Exception:
            dp = None
        if dp:
            target = reverse("site_kit:program_detail_print_studio", kwargs={"program_slug": dp.slug})
            qs = request.META.get("QUERY_STRING", "")
            return redirect(f"{target}?{qs}" if qs else target)
    ctx = _build_program_print_context(request, program_slug=program_slug, studio_mode=True)
    return render(request, "site_kit/program_print_studio.html", ctx)


def annual_program_pdf_view(request, program_slug=None):
    fmt = (request.GET.get("format") or "").strip().lower()
    want_server_pdf = fmt == "pdf" or (request.GET.get("download") or "").strip() in ("1", "true", "yes")
    ctx = _build_program_print_context(request, program_slug=program_slug, studio_mode=False)

    if want_server_pdf:
        from design_studio.pdf import render_pdf_response
        return render_pdf_response(
            "site_kit/annual_program_pdf.html",
            ctx,
            filename=f"programm-{ctx['active_year']}.pdf",
            request=request,
        )

    # Default (recommended): magazine-grade browser print / Save-as-PDF brochure with slim top bar
    return render(request, "site_kit/program_print_studio.html", ctx)


def event_registration_view(request):
    request._ops_strict_csp = True
    ctx = _public_base_context(request)
    event_obj = None
    reg_count = 0
    is_full = False
    form_collection = None
    tariff_options = []

    ev_id = (request.GET.get("event") or "").strip()
    if ev_id.isdigit() and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent

            event_obj = (
                CalendarEvent.objects.select_related("offering_template")
                .filter(pk=int(ev_id), is_public=True)
                .first()
            )
            if event_obj:
                reg_count = _get_event_registration_counts().get(str(event_obj.id), 0)
                if event_obj.max_participants and reg_count >= event_obj.max_participants:
                    is_full = True
        except Exception:
            event_obj = None

    def _fmt_eur(val):
        if val is None:
            return ""
        return f"{val:.2f}".replace(".", ",") + " €"

    tpl_ev = getattr(event_obj, "offering_template", None) if event_obj else None
    fee_member = (
        event_obj.fee_amount
        if (event_obj and event_obj.fee_amount is not None)
        else (tpl_ev.fee_amount if (tpl_ev and tpl_ev.fee_amount is not None) else None)
    )
    fee_non_member = tpl_ev.fee_non_member if (tpl_ev and tpl_ev.fee_non_member is not None) else None
    fee_reduced = tpl_ev.fee_reduced if (tpl_ev and tpl_ev.fee_reduced is not None) else None
    has_any_fee = any(f is not None for f in (fee_member, fee_non_member, fee_reduced))
    eff_non_member = fee_non_member if fee_non_member is not None else fee_member

    tariff_options = [
        {
            "value": "Mitglied",
            "label": "Mitglied",
            "amount_raw": f"{fee_member:.2f}" if fee_member is not None else "",
            "amount_display": _fmt_eur(fee_member) if fee_member is not None else "",
        },
        {
            "value": "Nichtmitglied / Gast",
            "label": "Nichtmitglied / Gast",
            "amount_raw": f"{eff_non_member:.2f}" if eff_non_member is not None else "",
            "amount_display": _fmt_eur(eff_non_member) if eff_non_member is not None else "",
        },
    ]
    if fee_reduced is not None:
        tariff_options.append({
            "value": "Ermäßigt",
            "label": "Ermäßigt",
            "amount_raw": f"{fee_reduced:.2f}",
            "amount_display": _fmt_eur(fee_reduced),
        })

    if apps.is_installed("list_kit"):
        try:
            from list_kit.models import Collection

            qs = Collection.objects.select_related("template").filter(is_public=True, allow_public_submit=True)
            form_collection = (
                qs.filter(template__inbox_logic="course_registration").first()
                or qs.filter(template__slug="kurs-anmeldung").first()
                or qs.filter(template__content_type="form_inbox").first()
            )
        except Exception:
            form_collection = None

    ctx.update({
        "event_obj": event_obj,
        "is_past": _is_event_past(event_obj) if event_obj else False,
        "reg_count": reg_count,
        "is_full": is_full,
        "form_collection": form_collection,
        "tariff_options": tariff_options,
        "has_any_fee": has_any_fee,
    })
    return render(request, "site_kit/event_registration.html", ctx)


def _resolve_form_header_text(raw_text: str) -> str:
    """Replace organization and bank placeholders using design_studio branding and domain_kit accounts."""
    text = (raw_text or "").strip()
    branding = {}
    if apps.is_installed("design_studio"):
        try:
            from design_studio.branding import get_branding_context
            branding = get_branding_context("print")
        except Exception:
            branding = {}

    bank_lines = []
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import AssetItem
            for acc in AssetItem.objects.filter(asset_type="account").order_by("title"):
                ident = (acc.identifier or "").strip()
                if ident:
                    bank_lines.append(f"{acc.title}: {ident}")
                elif acc.title:
                    bank_lines.append(acc.title)
        except Exception:
            pass
    if not bank_lines and branding.get("iban"):
        line = f"IBAN: {branding['iban']}"
        if branding.get("bic"):
            line += f" · BIC: {branding['bic']}"
        bank_lines.append(line)

    org_name = (branding.get("org_name") or "").strip()
    if not org_name:
        try:
            org_name = (SiteConfig.get_solo().site_name or "").strip()
        except Exception:
            org_name = ""

    if not text:
        parts = [p for p in (org_name, branding.get("address"), branding.get("website")) if p]
        return " · ".join(parts)

    bank_str = "\n".join(bank_lines) if bank_lines else "—"
    replacements = {
        "[[ORG_NAME]]": org_name,
        "[[ORG_ADDRESS]]": branding.get("address") or "",
        "[[ORG_EMAIL]]": branding.get("email") or "",
        "[[ORG_WEBSITE]]": branding.get("website") or "",
        "[[ORG_PHONE]]": branding.get("phone") or "",
        "[[ORG_IBAN]]": branding.get("iban") or "",
        "[[ORG_BIC]]": branding.get("bic") or "",
        "[[BANKVERBINDUNGEN]]": bank_str,
        "{{ vereinsname }}": org_name,
        "{{ organisationsname }}": org_name,
        "{{ adresse }}": branding.get("address") or "",
        "{{ webseite }}": branding.get("website") or "",
        "{{ email }}": branding.get("email") or "",
        "{{ telefon }}": branding.get("phone") or "",
        "{{ iban }}": branding.get("iban") or "",
        "{{ bic }}": branding.get("bic") or "",
        "{{ bankverbindungen }}": bank_str,
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text


def public_form_view(request, slug):
    request._ops_strict_csp = True
    if not apps.is_installed("list_kit"):
        raise Http404()
    from list_kit.models import Collection

    col = get_object_or_404(
        Collection.objects.select_related("template"),
        slug=slug,
        template__content_type="form_inbox",
    )
    ctx = _public_base_context(request)
    ctx["form_collection"] = col
    ctx["form_header_text"] = _resolve_form_header_text(col.template.description)
    return render(request, "site_kit/public_form.html", ctx)


def imprint_view(request):
    request._ops_strict_csp = True
    from .legal import get_default_imprint_template, render_legal_markdown, render_legal_text

    ctx = _public_base_context(request)
    ctx["legal_title"] = "Impressum"
    raw = (ctx["site_cfg"].imprint_text or "").strip() or get_default_imprint_template()
    ctx["legal_body"] = render_legal_text(raw, ctx["site_cfg"], request=request)
    ctx["legal_html"] = render_legal_markdown(ctx["legal_body"])
    return render(request, "site_kit/legal.html", ctx)


def privacy_view(request):
    request._ops_strict_csp = True
    from .legal import DEFAULT_PRIVACY_TEMPLATE, render_legal_markdown, render_legal_text

    ctx = _public_base_context(request)
    ctx["legal_title"] = "Datenschutzerklärung"
    raw = (ctx["site_cfg"].privacy_text or "").strip() or DEFAULT_PRIVACY_TEMPLATE
    ctx["legal_body"] = render_legal_text(raw, ctx["site_cfg"], request=request)
    ctx["legal_html"] = render_legal_markdown(ctx["legal_body"])
    return render(request, "site_kit/legal.html", ctx)


def sitemap_view(request):
    base = request.build_absolute_uri("/").rstrip("/")
    urls = [f"{base}/", f"{base}/news/", f"{base}/termine/", f"{base}/impressum/", f"{base}/datenschutz/"]
    for p in PublicPage.objects.filter(is_published=True, is_home=False):
        urls.append(f"{base}/seite/{p.slug}/")
    if apps.is_installed("list_kit"):
        try:
            from list_kit.services import get_published_entries
            for e in get_published_entries(content_type="news", limit=100):
                urls.append(f"{base}/news/{e.slug}/")
        except Exception:
            pass
    xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        xml.append(f"<url><loc>{escape(u)}</loc></url>")
    xml.append("</urlset>")
    return HttpResponse("\n".join(xml), content_type="application/xml; charset=utf-8")


def robots_view(request):
    base = request.build_absolute_uri("/").rstrip("/")
    lines = ["User-agent: *", "Allow: /", f"Sitemap: {base}/sitemap.xml"]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def news_rss_view(request):
    cfg = SiteConfig.get_solo()
    base = request.build_absolute_uri("/").rstrip("/")
    items = []
    if apps.is_installed("list_kit"):
        try:
            from list_kit.services import get_published_entries
            items = get_published_entries(content_type="news", limit=20)
        except Exception:
            items = []
    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0"><channel>',
        f"<title>{escape(cfg.site_name)} – News</title>",
        f"<link>{escape(base)}/news/</link>",
        f"<description>{escape(cfg.tagline or cfg.site_name)}</description>",
    ]
    for e in items:
        link = f"{base}/news/{e.slug}/"
        xml.append(f"<item><title>{escape(e.title)}</title><link>{escape(link)}</link><description>{escape(e.notes[:300])}</description></item>")
    xml.append("</channel></rss>")
    return HttpResponse("\n".join(xml), content_type="application/rss+xml; charset=utf-8")


_ALLOWED_HTML_TAGS = {
    "p", "br", "hr", "h2", "h3", "h4", "h5", "strong", "b", "em", "i", "u",
    "ul", "ol", "li", "blockquote", "a", "img", "div", "span", "font", "table", "thead",
    "tbody", "tr", "th", "td",
}
_VOID_HTML_TAGS = {"br", "hr", "img"}
_STRIP_VOID_TAGS = {"embed"}
_STRIP_WITH_CONTENT_TAGS = {"script", "style", "iframe", "object", "svg", "form"}
_ALLOWED_STYLE_PROPS = {
    "color", "background-color", "text-align", "font-weight", "font-style",
    "text-decoration", "max-width", "width", "height", "border-radius",
}


def _sanitize_safe_url(raw: str) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    low = val.lower()
    if low.startswith(("http://", "https://", "mailto:", "tel:", "#")):
        return val
    if val.startswith("/") and not val.startswith("//"):
        return val
    return ""


def _sanitize_inline_style(raw_style: str) -> str:
    safe_parts = []
    for decl in (raw_style or "").split(";"):
        if ":" not in decl:
            continue
        prop, val = decl.split(":", 1)
        prop_l = prop.strip().lower()
        val_s = val.strip()
        if prop_l not in _ALLOWED_STYLE_PROPS or not val_s or "\\" in val_s:
            continue
        val_l = val_s.lower()
        if any(bad in val_l for bad in ("url(", "expression(", "javascript:", "@import")):
            continue
        safe_parts.append(f"{prop_l}: {val_s}")
    return "; ".join(safe_parts)


class _SafeHtmlSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in _STRIP_VOID_TAGS:
            return
        if t in _STRIP_WITH_CONTENT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0 or t not in _ALLOWED_HTML_TAGS:
            return
        clean_attrs = []
        for k, v in attrs:
            kl = (k or "").lower()
            if kl == "class" and v:
                safe_cls = re.sub(r"[^A-Za-z0-9 _-]", "", v).strip()
                if safe_cls:
                    clean_attrs.append(f'class="{html.escape(safe_cls, quote=True)}"')
            elif kl == "style" and v:
                safe_style = _sanitize_inline_style(v)
                if safe_style:
                    clean_attrs.append(f'style="{html.escape(safe_style, quote=True)}"')
            elif t == "font" and kl == "color" and v:
                safe_col = _sanitize_inline_style(f"color: {v}")
                if safe_col:
                    clean_attrs.append(f'style="{html.escape(safe_col, quote=True)}"')
            elif t == "a" and kl == "href" and v:
                vl = _sanitize_safe_url(v)
                if vl:
                    clean_attrs.append(f'href="{html.escape(vl, quote=True)}"')
            elif t == "a" and kl == "target" and v in ("_blank", "_self"):
                clean_attrs.append(f'target="{v}"')
            elif t == "img" and kl == "src" and v:
                vl = v.strip()
                if vl.startswith(("http://", "https://", "data:image/")) or (vl.startswith("/") and not vl.startswith("//")):
                    clean_attrs.append(f'src="{html.escape(vl, quote=True)}"')
            elif t == "img" and kl == "alt" and v is not None:
                clean_attrs.append(f'alt="{html.escape(v, quote=True)}"')
        attr_str = (" " + " ".join(clean_attrs)) if clean_attrs else ""
        self.out.append(f"<{t}{attr_str}>")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in _STRIP_WITH_CONTENT_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0 or t not in _ALLOWED_HTML_TAGS or t in _VOID_HTML_TAGS:
            return
        self.out.append(f"</{t}>")

    def handle_data(self, data):
        if self._skip_depth == 0:
            self.out.append(escape(data))

    def handle_entityref(self, name):
        if self._skip_depth == 0:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if self._skip_depth == 0:
            self.out.append(f"&#{name};")


def _sanitize_rich_html(raw_html: str) -> str:
    parser = _SafeHtmlSanitizer()
    parser.feed(raw_html or "")
    parser.close()
    return "".join(parser.out).strip()


def _parse_col_span(raw_val) -> int:
    try:
        val = int(raw_val)
        return val if val in (12, 9, 8, 6, 4, 3) else 12
    except (TypeError, ValueError):
        return 12


def _parse_block_layout_config(request, existing_cfg=None) -> dict:
    cfg = dict(existing_cfg) if isinstance(existing_cfg, dict) else {}
    sv = (request.POST.get("style_variant") or cfg.get("style_variant") or "card").strip()
    cfg["style_variant"] = (
        sv if sv in ("card", "solid", "flat", "flat_solid", "subtle", "primary", "bg_image") else "card"
    )
    if "block_padding" in request.POST:
        bp = (request.POST.get("block_padding") or "normal").strip()
        cfg["block_padding"] = bp if bp in ("none", "compact", "normal", "spacious") else "normal"
    if "text_align" in request.POST:
        ta = (request.POST.get("text_align") or "auto").strip()
        cfg["text_align"] = ta if ta in ("auto", "left", "center", "right") else "auto"
    if "block_anchor" in request.POST:
        from django.utils.text import slugify
        raw_anc = (request.POST.get("block_anchor") or "").strip().lstrip("#")
        clean_anc = slugify(raw_anc)[:60]
        if clean_anc:
            cfg["anchor"] = clean_anc
        else:
            cfg.pop("anchor", None)
    if "bg_color" in request.POST:
        raw_bgc = (request.POST.get("bg_color") or "").strip()
        if len(raw_bgc) == 7 and raw_bgc.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in raw_bgc[1:]):
            cfg["bg_color"] = raw_bgc.lower()
        else:
            cfg["bg_color"] = ""
    if "bg_image_url" in request.POST:
        cfg["bg_image_url"] = (request.POST.get("bg_image_url") or "").strip()[:300]
    if "bg_overlay" in request.POST:
        bo = (request.POST.get("bg_overlay") or "dark").strip()
        cfg["bg_overlay"] = bo if bo in ("dark", "light", "none") else "dark"
    if "bg_position" in request.POST:
        bp = (request.POST.get("bg_position") or "center").strip()
        cfg["bg_position"] = bp if bp in ("center", "right bottom", "right top", "right center", "left bottom", "left top") else "center"
    if "bg_size" in request.POST:
        bsz = (request.POST.get("bg_size") or "cover").strip()
        cfg["bg_size"] = bsz if bsz in ("cover", "contain", "auto 65%", "auto 40%") else "cover"
    ip = (request.POST.get("image_position") or cfg.get("image_position") or "middle-right").strip()
    valid_ip = (
        "right", "left", "top", "bottom",
        "top-left", "top-center", "top-right",
        "middle-left", "middle-center", "middle-right",
        "bottom-left", "bottom-center", "bottom-right",
    )
    cfg["image_position"] = ip if ip in valid_ip else "middle-right"
    ishape = (request.POST.get("image_shape") or cfg.get("image_shape") or "rounded").strip()
    cfg["image_shape"] = ishape if ishape in ("rounded", "square", "circle") else "rounded"
    iasp = (request.POST.get("image_aspect") or cfg.get("image_aspect") or "auto").strip()
    cfg["image_aspect"] = iasp if iasp in ("auto", "landscape", "portrait", "square") else "auto"
    if "image_flat" in request.POST or "layout_fields_present" in request.POST:
        cfg["image_flat"] = request.POST.get("image_flat") == "on"
    if "compact" in request.POST or "layout_fields_present" in request.POST:
        cfg["compact"] = request.POST.get("compact") == "on"
    if "cta_layout" in request.POST:
        cl = (request.POST.get("cta_layout") or "row").strip()
        cfg["cta_layout"] = cl if cl in ("row", "stack", "row_stack_mobile") else "row"
    for idx, default_style in ((2, "outline"), (3, "soft")):
        lbl_key = f"cta_{idx}_label"
        url_key = f"cta_{idx}_url"
        sty_key = f"cta_{idx}_style"
        if lbl_key in request.POST:
            val_lbl = (request.POST.get(lbl_key) or "").strip()[:80]
            if val_lbl:
                cfg[lbl_key] = val_lbl
            else:
                cfg.pop(lbl_key, None)
        if url_key in request.POST:
            val_url = _sanitize_safe_url(request.POST.get(url_key) or "")[:255]
            if val_url:
                cfg[url_key] = val_url
            else:
                cfg.pop(url_key, None)
        if sty_key in request.POST:
            val_sty = (request.POST.get(sty_key) or default_style).strip()
            cfg[sty_key] = val_sty if val_sty in ("solid", "outline", "soft") else default_style
    if "show_photos" in request.POST or "people_layout_present" in request.POST:
        cfg["show_photos"] = request.POST.get("show_photos") == "on"
        cfg["show_job_title"] = request.POST.get("show_job_title") == "on"
        cfg["show_email"] = request.POST.get("show_email") == "on"
    if "person_col_span" in request.POST:
        raw_pcs = (request.POST.get("person_col_span") or "").strip()
        cfg["person_col_span"] = int(raw_pcs) if raw_pcs.isdigit() and int(raw_pcs) in (12, 6, 4, 3) else 4
    if "person_card_style" in request.POST:
        pcs = (request.POST.get("person_card_style") or "card").strip()
        cfg["person_card_style"] = pcs if pcs in ("card", "horizontal", "flat", "minimal") else "card"
    if "people_layout" in request.POST:
        pl = (request.POST.get("people_layout") or "grid").strip()
        cfg["people_layout"] = pl if pl in ("grid", "carousel") else "grid"
    if "people_order" in request.POST:
        po = (request.POST.get("people_order") or "last_name").strip()
        cfg["people_order"] = po if po in ("last_name", "first_name", "newest", "oldest", "random") else "last_name"
    if "news_layout" in request.POST:
        nl = (request.POST.get("news_layout") or "grid").strip()
        cfg["news_layout"] = nl if nl in ("grid", "carousel") else "grid"
    if "card_order" in request.POST:
        co = (request.POST.get("card_order") or "").strip()
        cfg["card_order"] = co if co in ("image_top", "title_top", "image_left", "image_right", "no_image") else ""
    if "news_image_source" in request.POST:
        nis = (request.POST.get("news_image_source") or "cover_only").strip()
        cfg["news_image_source"] = nis if nis in ("cover_only", "cover_or_gallery") else "cover_only"
    if "news_density" in request.POST:
        nd = (request.POST.get("news_density") or "full").strip()
        cfg["news_density"] = nd if nd in ("full", "compact", "single_line") else "full"
    if "news_image_fit" in request.POST:
        nif = (request.POST.get("news_image_fit") or "contain").strip()
        cfg["news_image_fit"] = nif if nif in ("contain", "cover") else "contain"
    if "news_options_present" in request.POST or "artwork_options_present" in request.POST:
        cfg["show_news_images"] = request.POST.get("show_news_images") == "on"
        cfg["show_entry_person"] = request.POST.get("show_entry_person") == "on"
    if "news_options_present" in request.POST:
        cfg["show_collection_title"] = request.POST.get("show_collection_title") == "on"
    if "artwork_options_present" in request.POST:
        cfg["show_filters"] = request.POST.get("show_filters") == "on"
    if "shop_options_present" in request.POST:
        cfg["category_slug"] = (request.POST.get("shop_category_slug") or "").strip()[:120]
        cfg["exclude_category_slug"] = (request.POST.get("shop_exclude_category_slug") or "").strip()[:120]
        cfg["all_label"] = (request.POST.get("shop_all_label") or "").strip()[:40]
        cfg["show_filters"] = request.POST.get("shop_show_filters") == "on"
        cfg["show_cart_btn"] = request.POST.get("shop_show_cart_btn") == "on"
        cfg["show_mood_finder_btn"] = request.POST.get("shop_show_mood_finder_btn") == "on"
        try:
            raw_lim = int(request.POST.get("shop_limit") or 0)
            cfg["limit"] = max(0, min(200, raw_lim))
        except (TypeError, ValueError):
            cfg["limit"] = 0
    if "mood_finder_disclaimer" in request.POST:
        cfg["disclaimer"] = (request.POST.get("mood_finder_disclaimer") or "").strip()[:800]
    if "quick_links_present" in request.POST:
        ll = (request.POST.get("links_layout") or "grid_3").strip()
        cfg["links_layout"] = ll if ll in ("stack", "inline", "grid_2", "grid_3", "grid_4") else "grid_3"
        ls = (request.POST.get("links_style") or "cards").strip()
        cfg["links_style"] = ls if ls in ("cards", "pills", "minimal") else "cards"
        cfg["show_icons"] = request.POST.get("show_icons") == "on"
        raw_links = (request.POST.get("quick_links_json") or "").strip()
        parsed_links = []
        if raw_links:
            try:
                loaded = json.loads(raw_links)
                if isinstance(loaded, list):
                    for item in loaded[:24]:
                        if not isinstance(item, dict):
                            continue
                        lbl = str(item.get("label") or "").strip()[:80]
                        url = str(item.get("url") or "").strip()[:300]
                        if lbl and url:
                            acc = str(item.get("accent") or "primary").strip()
                            parsed_links.append({
                                "label": lbl,
                                "subtitle": str(item.get("subtitle") or "").strip()[:140],
                                "url": url,
                                "icon": str(item.get("icon") or "").strip()[:48],
                                "accent": acc if acc in ("primary", "secondary", "success", "info", "warning", "danger") else "primary",
                                "new_tab": bool(item.get("new_tab")),
                            })
            except Exception:
                logger.exception("site_kit handled exception")
        elif "ql_label" in request.POST:
            lbls = request.POST.getlist("ql_label")
            urls = request.POST.getlist("ql_url")
            subs = request.POST.getlist("ql_subtitle")
            icons = request.POST.getlist("ql_icon")
            accs = request.POST.getlist("ql_accent")
            tabs = request.POST.getlist("ql_new_tab")
            for idx, lbl in enumerate(lbls[:24]):
                lbl_c = (lbl or "").strip()[:80]
                url_c = (urls[idx] if idx < len(urls) else "").strip()[:300]
                if lbl_c and url_c:
                    acc = (accs[idx] if idx < len(accs) else "primary").strip()
                    nt_val = (tabs[idx] if idx < len(tabs) else "").strip()
                    parsed_links.append({
                        "label": lbl_c,
                        "subtitle": (subs[idx] if idx < len(subs) else "").strip()[:140],
                        "url": url_c,
                        "icon": (icons[idx] if idx < len(icons) else "").strip()[:48],
                        "accent": acc if acc in ("primary", "secondary", "success", "info", "warning", "danger") else "primary",
                        "new_tab": nt_val in ("1", "true", "on", "yes"),
                    })
        cfg["links"] = parsed_links
    if "video_url" in request.POST:
        cfg["video_url"] = (request.POST.get("video_url") or "").strip()[:300]
        if "video_padding" in request.POST:
            vp = (request.POST.get("video_padding") or "normal").strip()
            cfg["video_padding"] = vp if vp in ("normal", "narrow", "none") else "normal"
        cfg["video_autoplay"] = request.POST.get("video_autoplay") in ("1", "on", "true")
    if "gallery_layout" in request.POST:
        gl = (request.POST.get("gallery_layout") or "grid").strip()
        cfg["gallery_layout"] = gl if gl in ("grid", "carousel") else "grid"
    if "gallery_cols" in request.POST:
        gc = (request.POST.get("gallery_cols") or "").strip()
        cfg["gallery_cols"] = int(gc) if gc.isdigit() and int(gc) in (2, 3, 4) else 3
    if "gallery_interval" in request.POST:
        gi = (request.POST.get("gallery_interval") or "").strip()
        cfg["gallery_interval"] = int(gi) if gi.isdigit() and int(gi) in (0, 3000, 5000, 8000) else 0
    if "gallery_caption_mode" in request.POST:
        gcm = (request.POST.get("gallery_caption_mode") or "below").strip()
        cfg["gallery_caption_mode"] = gcm if gcm in ("below", "overlay", "none") else "below"
    if "gallery_show_thumbs" in request.POST:
        cfg["gallery_show_thumbs"] = (request.POST.get("gallery_show_thumbs") or "1").strip() != "0"
    if "gallery_height" in request.POST:
        gh = (request.POST.get("gallery_height") or "").strip()
        cfg["gallery_height"] = int(gh) if gh.isdigit() and int(gh) in (300, 440, 580) else 440
    if "linked_event_id" in request.POST:
        cfg["linked_event_id"] = (request.POST.get("linked_event_id") or "").strip()[:20]
    if "linked_person_id" in request.POST:
        cfg["linked_person_id"] = (request.POST.get("linked_person_id") or "").strip()[:20]
    if "role_filters" in request.POST or "people_layout_present" in request.POST or "role_filter" in request.POST:
        r_vals = [v.strip()[:60] for v in request.POST.getlist("role_filters") if v.strip()]
        if not r_vals and (request.POST.get("role_filter") or "").strip():
            r_vals = [(request.POST.get("role_filter") or "").strip()[:60]]
        cfg["role_filters"] = r_vals
        cfg["role_filter"] = ", ".join(r_vals)[:60]
    if "category_filters" in request.POST or "people_layout_present" in request.POST or "category_filter" in request.POST:
        c_vals = [v.strip()[:60] for v in request.POST.getlist("category_filters") if v.strip()]
        if not c_vals and (request.POST.get("category_filter") or "").strip():
            c_vals = [(request.POST.get("category_filter") or "").strip()[:60]]
        cfg["category_filters"] = c_vals
        cfg["category_filter"] = ", ".join(c_vals)[:60]
    if "collection_slug" in request.POST:
        cfg["collection_slug"] = (request.POST.get("collection_slug") or "").strip()[:80]
    if "collection_sort" in request.POST:
        cs = (request.POST.get("collection_sort") or "").strip()
        cfg["collection_sort"] = cs if cs in ("", "position", "title", "created_desc", "created_asc", "status") else ""
    if "collection_category" in request.POST:
        cfg["collection_category"] = (request.POST.get("collection_category") or "").strip()[:60]
    if "image_size" in request.POST:
        isz = (request.POST.get("image_size") or "md").strip()
        cfg["image_size"] = isz if isz in ("xs", "s", "sm", "m", "md", "l", "lg", "xl", "full") else "md"
    if "image_options_present" in request.POST or "news_options_present" in request.POST or "people_layout_present" in request.POST:
        cfg["image_wrap"] = request.POST.get("image_wrap") == "on"
        cfg["full_footer"] = request.POST.get("full_footer") == "on"
    if "calendar_category" in request.POST:
        cfg["calendar_category"] = (request.POST.get("calendar_category") or "").strip()[:20]
    if "limit" in request.POST:
        raw_lim = (request.POST.get("limit") or "").strip()
        if raw_lim == "0" or raw_lim == "":
            cfg["limit"] = 0
        elif raw_lim.isdigit():
            cfg["limit"] = max(1, min(100, int(raw_lim)))
    if "events_block_options_present" in request.POST:
        cfg["show_highlights"] = request.POST.get("show_highlights") == "on"
        cfg["show_category_badge"] = request.POST.get("show_category_badge") == "on"
    if "program_slug" in request.POST or "program_layout_present" in request.POST:
        cfg["program_slug"] = (request.POST.get("program_slug") or "").strip()[:80]
        cfg["program_year"] = (request.POST.get("program_year") or "").strip()[:10]
        pl = (request.POST.get("program_layout") or "cards").strip()
        cfg["program_layout"] = pl if pl in ("cards", "compact", "carousel") else "cards"
        cfg["show_filters"] = request.POST.get("show_filters") == "on"
        cfg["show_pdf_button"] = request.POST.get("show_pdf_button") == "on"
    if "field_link_style" in request.POST:
        fls = (request.POST.get("field_link_style") or "button").strip()
        cfg["field_link_style"] = fls if fls in ("button", "link") else "button"
    if "detail_link_label" in request.POST:
        cfg["detail_link_label"] = (request.POST.get("detail_link_label") or "").strip()[:80]
    if "default_url_label" in request.POST:
        cfg["default_url_label"] = (request.POST.get("default_url_label") or "").strip()[:80]
    if "faq_sort" in request.POST:
        fsort = (request.POST.get("faq_sort") or "position").strip()
        cfg["faq_sort"] = fsort if fsort in ("position", "created_desc", "created_asc", "title") else "position"
    if "faq_initial_state" in request.POST:
        fist = (request.POST.get("faq_initial_state") or "first_open").strip()
        cfg["faq_initial_state"] = fist if fist in ("first_open", "all_closed") else "first_open"
    if "downloads_cfg_present" in request.POST:
        cfg["doc_category"] = (request.POST.get("doc_category") or "").strip()[:20]
        cfg["doc_topic"] = (request.POST.get("doc_topic") or "").strip()[:32]
        dsort = (request.POST.get("doc_sort") or "newest").strip()
        cfg["doc_sort"] = dsort if dsort in ("newest", "title", "doc_date") else "newest"
        dlay = (request.POST.get("doc_layout") or "list").strip()
        cfg["doc_layout"] = dlay if dlay in ("list", "cards") else "list"
        cfg["doc_show_preview"] = request.POST.get("doc_show_preview") == "on"
        cfg["doc_show_meta"] = request.POST.get("doc_show_meta") == "on"
        cfg["selected_doc_ids"] = [int(x) for x in request.POST.getlist("selected_doc_ids") if str(x).isdigit()]
    if request.POST.get("dynamic_fields_present") == "1":
        if request.POST.get("override_template_fields_present") == "1":
            is_override = request.POST.get("override_template_fields") == "on"
            cfg["override_template_fields"] = is_override
        else:
            is_override = True
            cfg["override_template_fields"] = True
        if not is_override:
            cfg.pop("shown_fields", None)
            cfg.pop("hidden_fields", None)
        else:
            avail_keys = [k.strip()[:80] for k in request.POST.getlist("available_field_keys") if k.strip()]
            vis_keys = {k.strip()[:80] for k in request.POST.getlist("visible_fields") if k.strip()}
            dyn_mode = (request.POST.get("dynamic_fields_mode") or "opt_out").strip()
            if dyn_mode == "opt_in":
                card_defaults = {"subtitle", "start_date"}
                cfg["hidden_fields"] = [k for k in avail_keys if k in card_defaults and k not in vis_keys]
                cfg["shown_fields"] = [k for k in avail_keys if k not in card_defaults and k in vis_keys]
            else:
                cfg["hidden_fields"] = [k for k in avail_keys if k not in vis_keys]
            if "person" in avail_keys:
                cfg["show_entry_person"] = "person" in vis_keys
    return cfg


@_editor_required
def cockpit_view(request):
    cfg = SiteConfig.get_solo()
    pages = list(PublicPage.objects.all())
    published_count = sum(1 for p in pages if p.is_published)
    draft_count = len(pages) - published_count

    news_col = None
    recent_news = []
    news_total = 0
    open_submissions = []
    if apps.is_installed("list_kit"):
        try:
            from list_kit.models import Collection, Entry
            from list_kit.services import seed_default_templates

            news_col = Collection.objects.filter(template__content_type="news", is_public=True).first()
            if request.method == "POST" and request.POST.get("action") == "quick_news":
                title = (request.POST.get("title") or "").strip()[:255]
                notes = (request.POST.get("notes") or "").strip()
                if title:
                    if news_col is None:
                        tpl = next((t for t in seed_default_templates() if t.slug == "news-aktuelles"), None)
                        if tpl:
                            news_col = Collection.objects.create(
                                title="Aktuelles & News",
                                slug="news",
                                template=tpl,
                                owner=request.user,
                                responsible_user=request.user,
                                is_public=True,
                            )
                    if news_col is not None:
                        Entry.objects.create(
                            collection=news_col,
                            title=title,
                            subtitle=(request.POST.get("subtitle") or "").strip()[:280],
                            notes=notes,
                            visibility="public",
                            created_by=request.user,
                        )
                        messages.success(request, f"News „{title}“ veröffentlicht.")
                        return redirect("site_kit:cockpit")

            news_qs = Entry.objects.filter(collection__template__content_type="news").select_related("collection")
            news_total = news_qs.count()
            recent_news = list(news_qs.order_by("-is_pinned", "-created_at")[:6])
            open_submissions = list(
                Entry.objects.filter(collection__template__content_type="form_inbox", is_completed=False)
                .exclude(status__iexact="Abgelehnt")
                .select_related("collection")
                .order_by("-created_at")[:8]
            )
        except Exception:
            pass

    upcoming_events = []
    events_total = 0
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent

            now = timezone.now()
            reg_counts = _get_event_registration_counts()
            ev_qs = CalendarEvent.objects.filter(is_public=True, end_at__gte=now).select_related("category").order_by("start_at")
            events_total = ev_qs.count()
            for ev in ev_qs[:6]:
                upcoming_events.append({
                    "event": ev,
                    "reg_count": reg_counts.get(str(ev.id), 0),
                })
        except Exception:
            pass

    public_docs_count = 0
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Document
            public_docs_count = Document.objects.filter(is_public=True).count()
        except Exception:
            pass

    return render(
        request,
        "site_kit/cockpit.html",
        {
            "site_cfg": cfg,
            "feeds_cfg": _get_feeds_config(cfg),
            "pages": pages,
            "published_count": published_count,
            "draft_count": draft_count,
            "news_col": news_col,
            "recent_news": recent_news,
            "news_total": news_total,
            "open_submissions": open_submissions,
            "upcoming_events": upcoming_events,
            "events_total": events_total,
            "public_docs_count": public_docs_count,
            "has_list_kit": apps.is_installed("list_kit"),
            "has_cal_kit": apps.is_installed("cal_kit"),
        },
    )


@_editor_required
def manage_view(request):
    cfg = SiteConfig.get_solo()
    can_edit_config = _has_site_config_access(request.user)
    if request.method == "POST":
        if request.POST.get("action") == "save_events_settings":
            el = (request.POST.get("events_layout") or "row").strip()
            ep = (request.POST.get("events_image_position") or "left").strip()
            cfg.events_layout = el if el in ("row", "cards", "stacked") else "row"
            cfg.events_image_position = ep if ep in ("left", "right", "top", "none") else "left"
            cfg.events_show_description = request.POST.get("events_show_description") == "on"
            cfg.events_group_by_category = request.POST.get("events_group_by_category") == "on"
            fc = _get_feeds_config(cfg)
            try:
                cols = int(request.POST.get("events_card_cols") or 3)
            except (TypeError, ValueError):
                cols = 3
            fc["events_card_cols"] = cols if cols in (2, 3) else 3
            fc["events_show_switcher"] = request.POST.get("events_show_switcher") == "on"
            fc["events_show_location"] = request.POST.get("events_show_location") == "on"
            fc["events_show_instructor"] = request.POST.get("events_show_instructor") == "on"
            fc["events_show_seats"] = request.POST.get("events_show_seats") == "on"
            fc["events_show_category_filter"] = request.POST.get("events_show_category_filter") == "on"
            fc["events_show_ical"] = request.POST.get("events_show_ical") == "on"
            cfg.feeds_config_json = fc
            cfg.save(update_fields=[
                "events_layout", "events_image_position", "events_show_description",
                "events_group_by_category", "feeds_config_json",
            ])
            messages.success(request, "Einstellungen für die Terminseite (/termine/) gespeichert.")
            return redirect(f"{reverse('site_kit:manage')}?tab=feeds")
        if request.POST.get("action") == "save_news_settings":
            fc = _get_feeds_config(cfg)
            nl = (request.POST.get("news_layout") or "grid_3").strip()
            nip = (request.POST.get("news_image_position") or "top").strip()
            try:
                npp = int(request.POST.get("news_per_page") or 18)
            except (TypeError, ValueError):
                npp = 18
            fc["news_layout"] = nl if nl in ("grid_3", "grid_2", "magazine", "list") else "grid_3"
            fc["news_image_position"] = nip if nip in ("top", "left", "right", "none") else "top"
            ndl = (request.POST.get("news_detail_layout") or "cover_text_gallery").strip()
            fc["news_detail_layout"] = ndl if ndl in ("cover_text_gallery", "cover_top_text_gallery", "cover_gallery_text") else "cover_text_gallery"
            fc["news_per_page"] = npp if npp in (6, 12, 18, 24) else 18
            fc["news_highlight_first"] = request.POST.get("news_highlight_first") == "on"
            fc["news_show_date"] = request.POST.get("news_show_date") == "on"
            fc["news_show_excerpt"] = request.POST.get("news_show_excerpt") == "on"
            fc["news_show_archive_btn"] = request.POST.get("news_show_archive_btn") == "on"
            fc["news_show_rss"] = request.POST.get("news_show_rss") == "on"
            cfg.feeds_config_json = fc
            cfg.save(update_fields=["feeds_config_json"])
            messages.success(request, "Einstellungen für die Newsseite (/news/) gespeichert.")
            return redirect(f"{reverse('site_kit:manage')}?tab=feeds")
        if request.POST.get("action") == "save_images_settings":
            fc = _get_feeds_config(cfg)
            il = (request.POST.get("images_layout") or "masonry").strip()
            try:
                ipp = int(request.POST.get("images_per_page") or 36)
            except (TypeError, ValueError):
                ipp = 36
            fc["images_layout"] = il if il in ("masonry", "grid_3", "grid_2", "grid_4", "albums") else "masonry"
            fc["images_per_page"] = ipp if ipp in (18, 24, 36, 48, 72) else 36
            fc["images_include_galleries"] = request.POST.get("images_include_galleries") == "on"
            fc["images_include_artworks"] = request.POST.get("images_include_artworks") == "on"
            fc["images_include_lists"] = request.POST.get("images_include_lists") == "on"
            fc["images_include_news"] = request.POST.get("images_include_news") == "on"
            fc["images_show_filters"] = request.POST.get("images_show_filters") == "on"
            fc["images_show_tags"] = request.POST.get("images_show_tags") == "on"
            fc["images_show_artists"] = request.POST.get("images_show_artists") == "on"
            fc["images_show_search"] = request.POST.get("images_show_search") == "on"
            fc["images_show_switcher"] = request.POST.get("images_show_switcher") == "on"
            fc["images_show_credit"] = request.POST.get("images_show_credit") == "on"
            cfg.feeds_config_json = fc
            cfg.save(update_fields=["feeds_config_json"])
            messages.success(request, "Einstellungen für die Bilderseite (/bilder/) gespeichert.")
            return redirect(f"{reverse('site_kit:manage')}?tab=feeds")
        if request.POST.get("action") == "save_person_detail_settings":
            fc = _get_feeds_config(cfg)
            pshape = (request.POST.get("person_photo_shape") or "rounded").strip()
            psize = (request.POST.get("person_photo_size") or "md").strip()
            ppos = (request.POST.get("person_photo_position") or "top").strip()
            try:
                acols = int(request.POST.get("person_artworks_cols") or 3)
            except (TypeError, ValueError):
                acols = 3
            fc["person_photo_shape"] = pshape if pshape in ("rounded", "circle", "portrait", "contain") else "rounded"
            fc["person_photo_size"] = psize if psize in ("sm", "md", "lg") else "md"
            fc["person_photo_position"] = ppos if ppos in ("top", "center") else "top"
            fc["person_artworks_cols"] = acols if acols in (2, 3, 4) else 3
            fc["person_show_roles"] = request.POST.get("person_show_roles") == "on"
            fc["person_show_job_title"] = request.POST.get("person_show_job_title") == "on"
            fc["person_show_email"] = request.POST.get("person_show_email") == "on"
            fc["person_show_phone"] = request.POST.get("person_show_phone") == "on"
            fc["person_show_website"] = request.POST.get("person_show_website") == "on"
            fc["person_show_bio"] = request.POST.get("person_show_bio") == "on"
            fc["person_show_upcoming_events"] = request.POST.get("person_show_upcoming_events") == "on"
            fc["person_show_past_events"] = request.POST.get("person_show_past_events") == "on"
            fc["person_hide_empty_sections"] = request.POST.get("person_hide_empty_sections") == "on"
            fc["person_show_docs"] = request.POST.get("person_show_docs") == "on"
            fc["person_show_artworks"] = request.POST.get("person_show_artworks") == "on"
            cfg.feeds_config_json = fc
            cfg.save(update_fields=["feeds_config_json"])
            messages.success(request, "Einstellungen für die Personen-Detailseite (/personen/<id>/) gespeichert.")
            return redirect(f"{reverse('site_kit:manage')}?tab=feeds#personDetailSettingsCard")
        if not can_edit_config:
            return HttpResponseForbidden("Nur Leitung oder Administrator darf globale Webseiten-Einstellungen ändern.")
        if request.POST.get("action") == "save_footer_config":
            if not can_edit_config:
                return HttpResponseForbidden("Nur Leitung oder Administrator darf Footer-Einstellungen ändern.")
            if "footer_text" in request.POST:
                cfg.footer_text = (request.POST.get("footer_text") or "").strip()[:220]
            cfg.footer_config_json = parse_footer_config_post(request.POST)
            cfg.save(update_fields=["footer_text", "footer_config_json"])
            messages.success(request, "Footer-Einstellungen gespeichert.")
            return redirect(f"{reverse('site_kit:manage')}?tab=footer")
        if request.POST.get("action") == "reset_legal_defaults":
            from .legal import DEFAULT_IMPRINT_TEMPLATE, DEFAULT_PRIVACY_TEMPLATE
            cfg.imprint_text = DEFAULT_IMPRINT_TEMPLATE
            cfg.privacy_text = DEFAULT_PRIVACY_TEMPLATE
            cfg.save(update_fields=["imprint_text", "privacy_text"])
            messages.success(request, "Rechtssichere Standard-Vorlagen für Impressum & Datenschutz geladen.")
            return redirect("site_kit:manage")
        cfg.site_name = (request.POST.get("site_name") or cfg.site_name).strip()[:140]
        cfg.tagline = (request.POST.get("tagline") or "").strip()[:220]
        cfg.contact_email = (request.POST.get("contact_email") or "").strip()
        cfg.footer_text = (request.POST.get("footer_text") or "").strip()[:220]
        cfg.imprint_text = (request.POST.get("imprint_text") or "").strip()
        cfg.privacy_text = (request.POST.get("privacy_text") or "").strip()
        if "default_genre" in request.POST:
            cfg.default_genre = (request.POST.get("default_genre") or "").strip()[:40]
        if "logo_url" in request.POST:
            cfg.logo_url = (request.POST.get("logo_url") or "").strip()[:200]
        if request.FILES.get("logo"):
            cfg.logo = request.FILES["logo"]
        elif request.POST.get("remove_logo") == "1":
            cfg.logo = None
        if "logo_size" in request.POST:
            ls = (request.POST.get("logo_size") or "md").strip()
            if ls in ("sm", "md", "lg", "xl"):
                ncfg = dict(cfg.nav_config_json) if isinstance(cfg.nav_config_json, dict) else {}
                ncfg["logo_size"] = ls
                cfg.nav_config_json = ncfg
        cw = (request.POST.get("container_width") or cfg.container_width or "standard").strip()
        if cw in ("narrow", "standard", "wide", "full"):
            cfg.container_width = cw
        pm = (request.POST.get("page_margin") or cfg.page_margin or "normal").strip()
        if pm in ("minimal", "compact", "normal", "wide"):
            cfg.page_margin = pm
        bhs = (request.POST.get("block_header_style") or cfg.block_header_style or "clean").strip()
        if bhs in ("clean", "divider", "bar"):
            cfg.block_header_style = bhs
        hnm = (request.POST.get("home_nav_mode") or cfg.home_nav_mode or "icon_text").strip()
        if hnm in ("icon_text", "icon", "off"):
            cfg.home_nav_mode = hnm
        if "home_nav_label" in request.POST:
            cfg.home_nav_label = (request.POST.get("home_nav_label") or "Start").strip()[:40] or "Start"
        cfg.enable_demo_design_switcher = request.POST.get("enable_demo_design_switcher") == "on"
        raw_shop_mode = (request.POST.get("shop_mode") or "").strip()
        if raw_shop_mode in dict(SiteConfig.SHOP_MODE_CHOICES):
            cfg.shop_mode = raw_shop_mode
        if "shop_home_anchor" in request.POST:
            cfg.shop_home_anchor = (request.POST.get("shop_home_anchor") or "").strip().lstrip("#")[:80]
        cfg.save()
        messages.success(request, "Webseiten-Einstellungen gespeichert.")
        return redirect(f"{reverse('site_kit:manage')}?tab=settings")

    feat_programs = _site_feature_enabled("programs")
    feat_events = _site_feature_enabled("public_events")
    feat_news = _site_feature_enabled("public_news")
    feat_people = _site_feature_enabled("public_people")
    feat_newsletter = _site_feature_enabled("newsletter")
    feat_artworks = _site_feature_enabled("artworks")

    sys_slugs = []
    if apps.is_installed("list_kit"):
        sys_slugs.append("sys-bilder")
    if feat_news:
        sys_slugs.append("news")
    if feat_events:
        sys_slugs.append("termine")
    if feat_programs:
        sys_slugs.append("programm")
    for sys_slug in sys_slugs:
        _ensure_system_page(sys_slug)
    pages = list(PublicPage.objects.all())
    for p in pages:
        p.disabled_feature_label = _page_disabled_feature_label(p.slug)
    active_tab = (request.GET.get("tab") or "pages").strip()
    if active_tab not in ("pages", "programs", "feeds", "footer", "settings"):
        active_tab = "pages"
    programs = []
    active_programs = []
    archived_programs = []
    program_card_mode_choices = []
    program_status_choices = []
    if feat_programs and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import OfferingTemplate, Program
            programs = list(Program.objects.all())
            for pr in programs:
                if pr.slug == "jahresprogramm":
                    pr_qs = OfferingTemplate.objects.filter(
                        Q(program=pr) | Q(program__isnull=True), is_active=True
                    )
                else:
                    pr_qs = OfferingTemplate.objects.filter(program=pr, is_active=True)
                pr.offering_count = pr_qs.count()
                pr.scheduled_count = pr_qs.filter(events__is_public=True).distinct().count()
                pr.unscheduled_count = max(0, pr.offering_count - pr.scheduled_count)
                if getattr(pr, "status", "published") == "archived":
                    archived_programs.append(pr)
                else:
                    active_programs.append(pr)
            program_card_mode_choices = Program.CARD_MODE_CHOICES
            program_status_choices = getattr(Program, "STATUS_CHOICES", [])
        except Exception:
            program_status_choices = []
    if active_tab == "programs" and not program_card_mode_choices:
        active_tab = "pages"
    from .models import PageTemplate
    from .page_templates import get_starter_pages_dir, list_all_page_templates
    return render(
        request,
        "site_kit/manage.html",
        {
            "site_cfg": cfg,
            "feeds_cfg": _get_feeds_config(cfg),
            "pages": pages,
            "page_templates": list_all_page_templates(),
            "page_template_categories": PageTemplate.CATEGORY_CHOICES,
            "starter_pages_available": get_starter_pages_dir() is not None,
            "active_tab": active_tab,
            "programs": programs,
            "active_programs": active_programs,
            "archived_programs": archived_programs,
            "program_card_mode_choices": program_card_mode_choices,
            "program_status_choices": program_status_choices,
            "show_feeds_events": feat_events,
            "show_feeds_news": feat_news,
            "show_feeds_people": feat_people,
            "show_newsletter_btn": feat_newsletter,
            "show_artworks_opts": feat_artworks,
            "can_edit_site_config": can_edit_config,
            "footer_cfg": get_footer_config(cfg),
            "footer_items_status": resolve_footer_items_with_status(cfg),
            "footer_preview_theme": resolve_footer_preview_theme(cfg),
            "footer_layout_choices": FOOTER_LAYOUT_CHOICES,
            "footer_separator_choices": FOOTER_SEPARATOR_CHOICES,
            "footer_surface_choices": FOOTER_SURFACE_CHOICES,
            "footer_spacing_choices": FOOTER_SPACING_CHOICES,
            "footer_text_position_choices": FOOTER_TEXT_POSITION_CHOICES,
            "footer_group_choices": FOOTER_GROUP_CHOICES,
            "social_platform_choices": SOCIAL_PLATFORM_CHOICES,
            "social_position_choices": SOCIAL_POSITION_CHOICES,
            "social_style_choices": SOCIAL_STYLE_CHOICES,
            "social_size_choices": SOCIAL_SIZE_CHOICES,
            "container_width_choices": SiteConfig.CONTAINER_WIDTH_CHOICES,
            "page_margin_choices": SiteConfig.PAGE_MARGIN_CHOICES,
            "block_header_style_choices": SiteConfig.BLOCK_HEADER_STYLE_CHOICES,
            "home_nav_mode_choices": SiteConfig.HOME_NAV_MODE_CHOICES,
            "program_hub_layout_choices": SiteConfig.PROGRAM_HUB_LAYOUT_CHOICES,
            "logo_size_choices": [
                ("sm", "Klein (32 px)"),
                ("md", "Mittel (44 px)"),
                ("lg", "Groß (56 px)"),
                ("xl", "Sehr groß (72 px)"),
            ],
            "current_logo_size": (
                (cfg.nav_config_json.get("logo_size") if isinstance(cfg.nav_config_json, dict) else "") or "md"
            ),
        },
    )


@_editor_required
def program_manage_view(request):
    if request.method == "POST" and apps.is_installed("cal_kit"):
        from cal_kit.models import Program
        action = (request.POST.get("action") or "create").strip()
        if action == "set_hub_layout":
            cfg = SiteConfig.get_solo()
            hl = (request.POST.get("program_hub_layout") or "cards_large").strip()
            if hl in dict(SiteConfig.PROGRAM_HUB_LAYOUT_CHOICES):
                cfg.program_hub_layout = hl
                cfg.save(update_fields=["program_hub_layout"])
                messages.success(request, "Darstellung der Übersichtsseite gespeichert.")
        elif action == "create":
            title = (request.POST.get("title") or "").strip()[:120]
            if title:
                try:
                    pos = int(request.POST.get("position") or 0)
                except (TypeError, ValueError):
                    pos = 0
                raw_st = (request.POST.get("status") or "").strip()
                valid_statuses = dict(getattr(Program, "STATUS_CHOICES", []))
                if raw_st in valid_statuses:
                    prog_status = raw_st
                    is_pub = raw_st in ("preview", "published")
                else:
                    is_pub = request.POST.get("is_public") == "on"
                    prog_status = "published" if is_pub else "draft"
                p = Program.objects.create(
                    title=title,
                    description=(request.POST.get("description") or "").strip(),
                    card_mode=(request.POST.get("card_mode") or "equal_max").strip(),
                    status=prog_status,
                    show_in_nav=False if prog_status == "archived" else (request.POST.get("show_in_nav") == "on"),
                    is_public=is_pub,
                    is_featured=request.POST.get("is_featured") == "on",
                    position=pos,
                )
                messages.success(request, f"Programm „{p.title}“ erstellt.")
        elif action == "update":
            from django.utils.text import slugify
            prog = get_object_or_404(Program, pk=request.POST.get("program_id"))
            old_slug = prog.slug
            title = (request.POST.get("title") or "").strip()[:120]
            if title:
                prog.title = title
            if "slug" in request.POST:
                raw_slug = (request.POST.get("slug") or "").strip()
                base_slug = slugify(raw_slug) if raw_slug else (slugify(prog.title) or "programm")
                cand = base_slug[:160]
                idx = 2
                while Program.objects.filter(slug=cand).exclude(pk=prog.pk).exists():
                    cand = f"{base_slug[:150]}-{idx}"
                    idx += 1
                prog.slug = cand
            prog.description = (request.POST.get("description") or "").strip()
            cm = (request.POST.get("card_mode") or "equal_max").strip()
            if cm in dict(Program.CARD_MODE_CHOICES):
                prog.card_mode = cm
            try:
                prog.position = int(request.POST.get("position") or 0)
            except (TypeError, ValueError):
                pass
            prog.show_in_nav = request.POST.get("show_in_nav") == "on"
            raw_st = (request.POST.get("status") or "").strip()
            valid_statuses = dict(getattr(Program, "STATUS_CHOICES", []))
            if raw_st in valid_statuses:
                prog.status = raw_st
                prog.is_public = raw_st in ("preview", "published")
                if raw_st == "archived":
                    prog.show_in_nav = False
            else:
                prog.is_public = request.POST.get("is_public") == "on"
                if not prog.is_public:
                    prog.status = "draft"
                elif getattr(prog, "status", "published") in ("draft", "archived"):
                    prog.status = "published"
            prog.is_featured = request.POST.get("is_featured") == "on"
            prog.save()
            old_page = PublicPage.objects.filter(slug=f"programm-{old_slug}").first()
            if old_page:
                new_page_slug = f"programm-{prog.slug}"
                if old_slug != prog.slug and not PublicPage.objects.filter(slug=new_page_slug).exclude(pk=old_page.pk).exists():
                    old_page.slug = new_page_slug
                old_page.title = prog.title[:160]
                old_page.save(update_fields=["slug", "title"])
                for blk in old_page.blocks.filter(block_type="annual_program"):
                    bcfg = dict(blk.config_json) if isinstance(blk.config_json, dict) else {}
                    bcfg["program_slug"] = prog.slug
                    blk.config_json = bcfg
                    blk.save(update_fields=["config_json"])
            sc = SiteConfig.get_solo()
            nav_cfg = dict(sc.nav_config_json) if isinstance(sc.nav_config_json, dict) else {}
            nav_items = dict(nav_cfg.get("items") or {}) if isinstance(nav_cfg.get("items"), dict) else {}
            old_nav_key = f"program:{old_slug}"
            new_nav_key = f"program:{prog.slug}"
            if old_nav_key in nav_items or new_nav_key in nav_items:
                entry = dict(nav_items.pop(old_nav_key, None) or nav_items.get(new_nav_key) or {})
                entry["visible"] = prog.show_in_nav
                nav_items[new_nav_key] = entry
                nav_cfg["items"] = nav_items
                sc.nav_config_json = nav_cfg
                sc.save(update_fields=["nav_config_json"])
            messages.success(request, f"Programm „{prog.title}“ aktualisiert.")
        elif action == "duplicate":
            import os
            from django.core.files.base import ContentFile
            from cal_kit.models import OfferingTemplate
            src = get_object_or_404(Program, pk=request.POST.get("program_id"))
            base_title = f"{src.title[:128]} – Kopie"
            new_title = base_title
            n = 2
            while Program.objects.filter(title=new_title).exists():
                suffix = f" – Kopie {n}"
                new_title = f"{src.title[:140 - len(suffix)]}{suffix}"
                n += 1
            dup_prog = Program.objects.create(
                title=new_title[:140],
                description=src.description,
                card_mode=src.card_mode,
                status="draft",
                show_in_nav=False,
                is_public=False,
                is_featured=False,
                position=src.position + 1,
            )
            if src.slug == "jahresprogramm":
                src_offerings = OfferingTemplate.objects.filter(
                    Q(program=src) | Q(program__isnull=True), is_active=True
                ).order_by("position", "title", "id")
            else:
                src_offerings = OfferingTemplate.objects.filter(
                    program=src, is_active=True
                ).order_by("position", "title", "id")
            copied = 0
            for tpl in src_offerings:
                new_off = OfferingTemplate(
                    user=request.user,
                    program=dup_prog,
                    category=tpl.category,
                    title=tpl.title,
                    description=tpl.description,
                    bring_along_note=tpl.bring_along_note,
                    material_note=tpl.material_note,
                    default_location=tpl.default_location,
                    default_duration_minutes=tpl.default_duration_minutes,
                    min_participants=tpl.min_participants,
                    max_participants=tpl.max_participants,
                    instructor_ref=tpl.instructor_ref,
                    instructor_name=tpl.instructor_name,
                    responsible_ref=tpl.responsible_ref,
                    responsible_name=tpl.responsible_name,
                    contract_ref=tpl.contract_ref,
                    fee_amount=tpl.fee_amount,
                    fee_non_member=tpl.fee_non_member,
                    fee_reduced=tpl.fee_reduced,
                    honorarium_amount=tpl.honorarium_amount,
                    show_in_program=tpl.show_in_program,
                    approval_status=tpl.approval_status,
                    is_active=True,
                    position=tpl.position,
                    image_url=tpl.image_url,
                    media_asset=tpl.media_asset,
                )
                if tpl.image:
                    try:
                        with tpl.image.open("rb") as f:
                            data = f.read()
                        new_off.image.save(os.path.basename(tpl.image.name), ContentFile(data), save=False)
                    except Exception:
                        pass
                new_off.save()
                copied += 1
            messages.success(request, f"Programm „{dup_prog.title}“ als Entwurf mit {copied} Vorlagen angelegt.")
        elif action == "archive":
            prog = get_object_or_404(Program, pk=request.POST.get("program_id"))
            prog.status = "archived"
            prog.is_public = False
            prog.show_in_nav = False
            prog.save(update_fields=["status", "is_public", "show_in_nav"])
            messages.success(request, f"Programm „{prog.title}“ archiviert.")
        elif action == "restore":
            prog = get_object_or_404(Program, pk=request.POST.get("program_id"))
            prog.status = "draft"
            prog.is_public = False
            prog.save(update_fields=["status", "is_public"])
            messages.success(request, f"Programm „{prog.title}“ als Entwurf wiederhergestellt.")
        elif action == "delete":
            prog = get_object_or_404(Program, pk=request.POST.get("program_id"))
            title = prog.title
            prog.delete()
            messages.success(request, f"Programm „{title}“ gelöscht.")
    return redirect(f"{reverse('site_kit:manage')}?tab=programs")


@_editor_required
def program_blocks_edit_view(request, pk):
    if not apps.is_installed("cal_kit"):
        raise Http404()
    from cal_kit.models import Program
    prog = get_object_or_404(Program, pk=pk)
    page = _ensure_system_page(f"programm-{prog.slug}")
    return redirect("site_kit:page_edit", pk=page.id)


def _warn_if_reserved_nav_page(request, page: PublicPage):
    return


@_editor_required
def system_page_edit_view(request, slug):
    if slug == "bilder":
        slug = "sys-bilder"
    if slug not in ("news", "termine", "programm", "sys-bilder"):
        raise Http404()
    page = _ensure_system_page(slug)
    return redirect("site_kit:page_edit", pk=page.id)


@_editor_required
def page_create_view(request):
    if request.method == "POST":
        title = (request.POST.get("title") or "").strip()
        template_key = (request.POST.get("template_key") or "").strip()
        apply_layout = request.POST.get("apply_layout") == "on"
        if template_key:
            from .page_templates import instantiate_page_from_template
            p = instantiate_page_from_template(
                template_key,
                title=title,
                is_home=request.POST.get("is_home") == "on",
                is_published=request.POST.get("is_published") == "on",
                apply_layout=apply_layout,
            )
            if p:
                p.show_in_nav = request.POST.get("show_in_nav") == "on"
                p.save(update_fields=["show_in_nav"])
                messages.success(request, f"Seite „{p.title}“ aus Vorlage erstellt.")
                _warn_if_reserved_nav_page(request, p)
                return redirect("site_kit:page_edit", pk=p.id)
            messages.error(request, "Seiten-Vorlage nicht gefunden.")
            return redirect("site_kit:manage")
        if title:
            p = PublicPage.objects.create(
                title=title[:160],
                is_home=request.POST.get("is_home") == "on",
                is_published=request.POST.get("is_published") == "on",
                show_in_nav=request.POST.get("show_in_nav") == "on",
            )
            messages.success(request, f"Seite „{p.title}“ erstellt.")
            _warn_if_reserved_nav_page(request, p)
            return redirect("site_kit:page_edit", pk=p.id)
    return redirect("site_kit:manage")


@_editor_required
def page_duplicate_view(request, pk):
    page = get_object_or_404(PublicPage, pk=pk)
    if request.method == "POST":
        from .page_templates import duplicate_public_page
        new_title = (request.POST.get("title") or "").strip()
        copy_page = duplicate_public_page(page, new_title=new_title, publish=False)
        messages.success(request, f"Seite „{page.title}“ wurde als „{copy_page.title}“ kopiert (inkl. {copy_page.blocks.count()} Blöcken).")
        return redirect("site_kit:page_edit", pk=copy_page.id)
    return redirect("site_kit:manage")


@_editor_required
def page_save_as_template_view(request, pk):
    page = get_object_or_404(PublicPage, pk=pk)
    if request.method == "POST":
        from .page_templates import save_page_as_template
        name = (request.POST.get("template_name") or page.title).strip()[:120]
        category = (request.POST.get("category") or "startseite").strip()
        description = (request.POST.get("description") or "").strip()[:240]
        include_layout = request.POST.get("include_layout") in ("1", "on", "true")
        save_to_starter = request.POST.get("save_to_starter") in ("1", "on", "true")
        tpl, starter_path = save_page_as_template(
            page,
            name=name,
            category=category,
            description=description,
            include_layout=include_layout,
            save_to_starter=save_to_starter,
        )
        msg = f"Seiten-Vorlage „{tpl.name}“ gespeichert ({len(tpl.blocks_json)} Blöcke)."
        if starter_path:
            msg += " Auch im Starter-Template abgelegt."
        messages.success(request, msg)
    return redirect("site_kit:manage")


@_editor_required
def page_template_delete_view(request):
    if request.method == "POST":
        from .models import PageTemplate
        from .page_templates import delete_page_template_file_in_starter
        tpl_key = (request.POST.get("template_key") or "").strip()
        also_starter = request.POST.get("delete_starter") in ("1", "on", "true")
        if tpl_key.startswith("db:"):
            slug = tpl_key.split(":", 1)[1].strip()
            deleted, _ = PageTemplate.objects.filter(slug=slug, is_builtin=False).delete()
            removed_file = delete_page_template_file_in_starter(slug) if also_starter else False
            if deleted or removed_file:
                messages.success(request, "Seiten-Vorlage gelöscht.")
            else:
                messages.warning(request, "Vorlage konnte nicht gelöscht werden.")
        elif tpl_key.startswith("file:"):
            slug = tpl_key.split(":", 1)[1].strip()
            if delete_page_template_file_in_starter(slug):
                messages.success(request, "Starter-Seiten-Vorlage gelöscht.")
            else:
                messages.warning(request, "Datei-Vorlage ist schreibgeschützt.")
    return redirect("site_kit:manage")


@_editor_required
def page_template_export_view(request):
    from .page_templates import resolve_page_template, serialize_page_template_json
    tpl_key = (request.GET.get("template") or "").strip()
    tpl = resolve_page_template(tpl_key)
    if not tpl:
        return HttpResponse("Seiten-Vorlage nicht gefunden.", status=404)
    payload = serialize_page_template_json(tpl)
    resp = HttpResponse(payload, content_type="application/json; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="page-template-{tpl["slug"]}.json"'
    return resp


@_editor_required
def page_template_import_view(request):
    if request.method == "POST":
        from .models import PageTemplate
        from .page_templates import parse_page_template_json, save_page_template_to_starter
        raw_text = ""
        if request.FILES.get("template_file"):
            try:
                raw_text = request.FILES["template_file"].read().decode("utf-8")
            except Exception:
                messages.error(request, "Datei konnte nicht als UTF-8 gelesen werden.")
                return redirect("site_kit:manage")
        else:
            raw_text = (request.POST.get("template_json") or "").strip()
        if not raw_text:
            messages.error(request, "Bitte eine JSON-Vorlage auswählen oder einfügen.")
            return redirect("site_kit:manage")
        parsed, err = parse_page_template_json(raw_text)
        if err or not parsed:
            messages.error(request, err or "Ungültige Seiten-Vorlage.")
            return redirect("site_kit:manage")
        tpl, _ = PageTemplate.objects.update_or_create(
            slug=parsed["slug"],
            defaults={
                "name": parsed["name"],
                "category": parsed["category"],
                "description": parsed["description"],
                "blocks_json": parsed["blocks"],
                "layout_json": parsed["layout"],
            },
        )
        if request.POST.get("save_to_starter") in ("1", "on", "true"):
            save_page_template_to_starter(
                tpl.slug, tpl.name, tpl.category, tpl.description, parsed["blocks"], parsed["layout"]
            )
        messages.success(request, f"Seiten-Vorlage „{tpl.name}“ importiert.")
    return redirect("site_kit:manage")


@_editor_required
def page_delete_view(request, pk):
    page = get_object_or_404(PublicPage, pk=pk)
    if request.method == "POST":
        title = page.title
        page.delete()
        messages.success(request, f"Seite „{title}“ gelöscht.")
    return redirect("site_kit:manage")


def _resolve_ds_media_asset(raw_id: str | None):
    val = (raw_id or "").strip()
    if not val:
        return None
    try:
        from design_studio.models import MediaAsset
        return MediaAsset.objects.filter(pk=val).first()
    except Exception:
        return None


def _store_uploaded_block_image(uploaded_file, *, category: str = "cards", title: str = "", user=None):
    """Route direct block image upload through design_studio WebP pipeline, falling back to raw file on error."""
    if not uploaded_file:
        return None, None
    if apps.is_installed("design_studio"):
        try:
            from design_studio.media_pipeline import process_and_store_media
            asset = process_and_store_media(
                uploaded_file,
                category=category,
                orientation="landscape",
                title=(title or "")[:160],
                user=user,
            )
            return asset, None
        except Exception:
            try:
                uploaded_file.seek(0)
            except Exception:
                logger.exception("site_kit handled exception")
    return None, uploaded_file


def _apply_block_image(request, block: PageBlock, *, category: str = "cards") -> None:
    """Single source of truth for block image updates/removal across all block types."""
    if request.POST.get("remove_image") == "1":
        block.image = None
        block.image_url = ""
        block.media_asset = None
        return
    if request.FILES.get("image"):
        up_asset, up_raw_img = _store_uploaded_block_image(
            request.FILES["image"],
            category=category,
            title=block.title,
            user=request.user,
        )
        if up_asset is not None:
            block.media_asset = up_asset
            block.image = None
            block.image_url = ""
        else:
            block.image = up_raw_img
            block.media_asset = None
            block.image_url = ""
        return
    if "image_url" in request.POST:
        block.image_url = (request.POST.get("image_url") or "").strip()[:200]
    if "media_asset_id" in request.POST:
        block.media_asset = _resolve_ds_media_asset(request.POST.get("media_asset_id"))


def _apply_block_bg_image(request, block: PageBlock) -> None:
    if "bg_media_asset_id" in request.POST:
        block.bg_media_asset = _resolve_ds_media_asset(request.POST.get("bg_media_asset_id"))
    if request.FILES.get("bg_image"):
        asset, raw_file = _store_uploaded_block_image(
            request.FILES["bg_image"],
            category="page_bg",
            title=block.title or "Hintergrund",
            user=request.user,
        )
        if asset is not None:
            block.bg_media_asset = asset
            block.bg_image = None
        else:
            block.bg_image = raw_file
    elif request.POST.get("remove_bg_image") == "1":
        block.bg_image = None
        block.bg_media_asset = None
        if isinstance(block.config_json, dict) and block.config_json.get("bg_image_url"):
            cfg = dict(block.config_json)
            cfg["bg_image_url"] = ""
            block.config_json = cfg


@_editor_required
def page_edit_view(request, pk):
    page = get_object_or_404(PublicPage, pk=pk)
    is_admin = bool(getattr(request.user, "is_staff", False) or getattr(request.user, "is_superuser", False))
    if request.method == "POST":
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in (request.headers.get("Accept") or "")
        action = request.POST.get("action") or "save_page"
        if action == "inline_edit_block":
            block = get_object_or_404(PageBlock, pk=request.POST.get("block_id"), page=page)
            if "title" in request.POST:
                block.title = (request.POST.get("title") or "").strip()[:180]
            if "subtitle" in request.POST:
                block.subtitle = (request.POST.get("subtitle") or "").strip()[:255]
            if "body" in request.POST:
                raw_body = (request.POST.get("body") or "").strip()
                block.body = _sanitize_rich_html(raw_body) if block.block_type == "rich_html" else raw_body
            if block.block_type != "rich_html" or is_admin:
                if "cta_label" in request.POST:
                    block.cta_label = (request.POST.get("cta_label") or "").strip()[:80]
                if "cta_url" in request.POST:
                    block.cta_url = _sanitize_safe_url(request.POST.get("cta_url") or "")[:255]
                if "media_asset_id" in request.POST:
                    block.media_asset = _resolve_ds_media_asset(request.POST.get("media_asset_id"))
                if request.POST.get("remove_image") == "1":
                    block.image = None
                    block.image_url = ""
                    block.media_asset = None
                if "image_aspect" in request.POST:
                    asp = (request.POST.get("image_aspect") or "").strip().lower()
                    if asp in ("landscape", "portrait", "square", "auto"):
                        cfg = dict(block.config_json or {})
                        cfg["image_aspect"] = asp
                        block.config_json = cfg
            block.save()
            if is_ajax:
                return JsonResponse({"ok": True, "block_id": block.id, "message": "Block gespeichert."})
            messages.success(request, "Inhaltsblock aktualisiert.")
            return redirect("site_kit:page_edit", pk=page.id)
        if action == "save_events_layout" and page.slug == "termine":
            sc = SiteConfig.get_solo()
            el = (request.POST.get("events_layout") or "row").strip()
            ep = (request.POST.get("events_image_position") or "left").strip()
            sc.events_layout = el if el in ("row", "cards", "stacked") else "row"
            sc.events_image_position = ep if ep in ("left", "right", "top") else "left"
            sc.save(update_fields=["events_layout", "events_image_position"])
            messages.success(request, "Darstellung der öffentlichen Termine gespeichert.")
            return redirect("site_kit:page_edit", pk=page.id)
        if action == "save_program_layout" and page.slug == "programm":
            sc = SiteConfig.get_solo()
            pm = (request.POST.get("program_card_mode") or "equal_max").strip()
            sc.program_card_mode = pm if pm in ("equal_max", "compact_uniform", "auto") else "equal_max"
            sc.save(update_fields=["program_card_mode"])
            messages.success(request, "Darstellung des Programms gespeichert.")
            return redirect("site_kit:page_edit", pk=page.id)
        if action == "add_block":
            btype = request.POST.get("block_type") or "text_image"
            if btype == "rich_html" and not is_admin:
                return HttpResponseForbidden("Nur Administratoren dürfen HTML-/WYSIWYG-Blöcke anlegen.")
            if btype in dict(PageBlock.BLOCK_TYPE_CHOICES):
                pos = (page.blocks.count() + 1) * 10
                raw_body = (request.POST.get("body") or "").strip()
                if btype == "rich_html":
                    raw_body = _sanitize_rich_html(raw_body)
                blk_title = (request.POST.get("title") or "").strip()[:180]
                img_cat = "hero" if btype == "hero" else "cards"
                up_asset, up_raw_img = _store_uploaded_block_image(
                    request.FILES.get("image"),
                    category=img_cat,
                    title=blk_title,
                    user=request.user,
                )
                bg_asset, bg_raw_img = _store_uploaded_block_image(
                    request.FILES.get("bg_image"),
                    category="page_bg",
                    title=blk_title or "Hintergrund",
                    user=request.user,
                )
                PageBlock.objects.create(
                    page=page,
                    block_type=btype,
                    col_span=_parse_col_span(request.POST.get("col_span")),
                    title=blk_title,
                    subtitle=(request.POST.get("subtitle") or "").strip()[:255],
                    body=raw_body,
                    image=up_raw_img,
                    image_url=(request.POST.get("image_url") or "").strip()[:200],
                    media_asset=up_asset or _resolve_ds_media_asset(request.POST.get("media_asset_id")),
                    bg_image=bg_raw_img,
                    bg_media_asset=bg_asset or _resolve_ds_media_asset(request.POST.get("bg_media_asset_id")),
                    video_file=request.FILES.get("video_file"),
                    cta_label=(request.POST.get("cta_label") or "").strip()[:80],
                    cta_url=_sanitize_safe_url(request.POST.get("cta_url") or "")[:255],
                    config_json=_parse_block_layout_config(request),
                    position=pos,
                )
                messages.success(request, "Inhaltsblock hinzugefügt.")
        elif action == "clear_block_image":
            block = get_object_or_404(PageBlock, pk=request.POST.get("block_id"), page=page)
            if block.block_type == "rich_html" and not is_admin:
                return HttpResponseForbidden("Nur Administratoren dürfen Bilder in HTML-Blöcken entfernen.")
            block.image = None
            block.image_url = ""
            block.media_asset = None
            block.save(update_fields=["image", "image_url", "media_asset"])
            messages.success(request, "Block-Bild wurde entfernt.")
            return redirect("site_kit:page_edit", pk=page.id)
        elif action == "edit_block":
            block = get_object_or_404(PageBlock, pk=request.POST.get("block_id"), page=page)
            block.title = (request.POST.get("title") or "").strip()[:180]
            block.subtitle = (request.POST.get("subtitle") or "").strip()[:255]
            raw_body = (request.POST.get("body") or "").strip()
            if block.block_type == "rich_html":
                if is_admin:
                    block.body = _sanitize_rich_html(raw_body)
                    block.col_span = _parse_col_span(request.POST.get("col_span"))
                    block.config_json = _parse_block_layout_config(request, block.config_json)
                    _apply_block_image(request, block, category="cards")
                    _apply_block_bg_image(request, block)
                else:
                    # Redakteure können bei Admin-HTML-Blöcken nur Text/Inhalt ändern, nicht Layout/Struktur
                    block.body = _sanitize_rich_html(raw_body)
            else:
                block.body = raw_body
                block.col_span = _parse_col_span(request.POST.get("col_span"))
                block.config_json = _parse_block_layout_config(request, block.config_json)
                _apply_block_image(
                    request,
                    block,
                    category="hero" if block.block_type == "hero" else "cards",
                )
                _apply_block_bg_image(request, block)
                if request.FILES.get("video_file"):
                    block.video_file = request.FILES["video_file"]
                elif request.POST.get("remove_video") == "1":
                    block.video_file = None
                if "cta_label" in request.POST:
                    block.cta_label = (request.POST.get("cta_label") or "").strip()[:80]
                if "cta_url" in request.POST:
                    block.cta_url = _sanitize_safe_url(request.POST.get("cta_url") or "")[:255]
            block.save()
            messages.success(request, "Inhaltsblock aktualisiert.")
        elif action == "move_block":
            bid = request.POST.get("block_id")
            direction = request.POST.get("direction")
            ordered = list(page.blocks.order_by("position", "id"))
            for idx, b in enumerate(ordered):
                if str(b.id) == str(bid):
                    swap_idx = idx - 1 if direction == "up" else idx + 1
                    if 0 <= swap_idx < len(ordered):
                        ordered[idx], ordered[swap_idx] = ordered[swap_idx], ordered[idx]
                        for pos_i, item_b in enumerate(ordered):
                            PageBlock.objects.filter(pk=item_b.id).update(position=(pos_i + 1) * 10)
                    break
        elif action == "delete_block":
            bid = request.POST.get("block_id")
            if bid:
                block = get_object_or_404(PageBlock, pk=bid, page=page)
                if block.block_type == "rich_html" and not is_admin:
                    return HttpResponseForbidden("Nur Administratoren dürfen HTML-/WYSIWYG-Blöcke löschen.")
                block.delete()
                messages.success(request, "Block entfernt.")
        elif action == "duplicate_block":
            bid = request.POST.get("block_id")
            if bid:
                src = get_object_or_404(PageBlock, pk=bid, page=page)
                if src.block_type == "rich_html" and not is_admin:
                    return HttpResponseForbidden("Nur Administratoren dürfen HTML-/WYSIWYG-Blöcke duplizieren.")
                from django.core.files.base import ContentFile
                dup = PageBlock.objects.create(
                    page=page,
                    block_type=src.block_type,
                    col_span=src.col_span,
                    title=(f"{src.title[:172]} (Kopie)" if src.title else ""),
                    subtitle=src.subtitle,
                    body=src.body,
                    cta_label=src.cta_label,
                    cta_url=src.cta_url,
                    image_url=src.image_url,
                    position=src.position + 5,
                    is_visible=src.is_visible,
                    config_json=dict(src.config_json or {}),
                )
                if src.image:
                    try:
                        with src.image.open("rb") as fh:
                            dup.image.save((src.image.name or "block.jpg").rsplit("/", 1)[-1], ContentFile(fh.read()), save=True)
                    except Exception:
                        pass
                if src.bg_image:
                    try:
                        with src.bg_image.open("rb") as fh:
                            dup.bg_image.save((src.bg_image.name or "block-bg.jpg").rsplit("/", 1)[-1], ContentFile(fh.read()), save=True)
                    except Exception:
                        pass
                if src.video_file:
                    try:
                        with src.video_file.open("rb") as fh:
                            dup.video_file.save((src.video_file.name or "video.mp4").rsplit("/", 1)[-1], ContentFile(fh.read()), save=True)
                    except Exception:
                        pass
                for pos_i, item_b in enumerate(page.blocks.order_by("position", "id")):
                    PageBlock.objects.filter(pk=item_b.id).update(position=(pos_i + 1) * 10)
                messages.success(request, "Block dupliziert.")
                return redirect(f"{reverse('site_kit:page_edit', args=[page.id])}?edit_block={dup.id}")
        elif action == "reorder_blocks":
            order_raw = (request.POST.get("order_json") or "").strip()
            try:
                ids = json.loads(order_raw)
                for idx, bid in enumerate(ids):
                    PageBlock.objects.filter(pk=bid, page=page).update(position=(idx + 1) * 10)
                messages.success(request, "Reihenfolge gespeichert.")
            except Exception:
                logger.exception("site_kit handled exception")
        else:
            from django.utils.text import slugify
            _sys_slugs = ("news", "termine", "programm", "sys-bilder")
            is_system_page = page.slug in _sys_slugs or page.slug.startswith("programm-")
            old_slug = page.slug
            page.title = (request.POST.get("title") or page.title).strip()[:160]
            if not is_system_page and "slug" in request.POST:
                raw_slug = (request.POST.get("slug") or "").strip()
                new_slug = slugify(raw_slug)[:160]
                if not new_slug:
                    err_msg = "Der URL-Slug darf nicht leer sein."
                    if is_ajax:
                        return JsonResponse({"ok": False, "error": err_msg}, status=400)
                    messages.error(request, err_msg)
                    return redirect("site_kit:page_edit", pk=page.id)
                if new_slug in _sys_slugs or new_slug.startswith("programm-"):
                    err_msg = f"Der Slug „{new_slug}“ ist für System-Seiten reserviert."
                    if is_ajax:
                        return JsonResponse({"ok": False, "error": err_msg}, status=400)
                    messages.error(request, err_msg)
                    return redirect("site_kit:page_edit", pk=page.id)
                if new_slug != old_slug and PublicPage.objects.exclude(pk=page.pk).filter(slug=new_slug).exists():
                    err_msg = f"Der URL-Slug „{new_slug}“ wird bereits von einer anderen Seite verwendet."
                    if is_ajax:
                        return JsonResponse({"ok": False, "error": err_msg}, status=400)
                    messages.error(request, err_msg)
                    return redirect("site_kit:page_edit", pk=page.id)
                page.slug = new_slug
            page.is_home = request.POST.get("is_home") == "on"
            page.is_published = request.POST.get("is_published") == "on"
            page.show_in_nav = False if is_system_page else (request.POST.get("show_in_nav") == "on")
            page.genre = (request.POST.get("genre") or "").strip()[:40]
            page.meta_description = (request.POST.get("meta_description") or "").strip()[:255]
            page.save()
            if page.slug != old_slug:
                sc = SiteConfig.get_solo()
                nav_cfg = dict(sc.nav_config_json) if isinstance(sc.nav_config_json, dict) else {}
                nav_items = dict(nav_cfg.get("items") or {}) if isinstance(nav_cfg.get("items"), dict) else {}
                old_key = f"page:{old_slug}"
                new_key = f"page:{page.slug}"
                changed_nav = False
                if old_key in nav_items:
                    nav_items[new_key] = nav_items.pop(old_key)
                    changed_nav = True
                for k_item, v_item in nav_items.items():
                    if isinstance(v_item, dict) and v_item.get("parent_key") == old_key:
                        v_copy = dict(v_item)
                        v_copy["parent_key"] = new_key
                        nav_items[k_item] = v_copy
                        changed_nav = True
                if changed_nav:
                    nav_cfg["items"] = nav_items
                    sc.nav_config_json = nav_cfg
                    sc.save(update_fields=["nav_config_json"])
            if is_ajax:
                return JsonResponse({"ok": True, "pk": page.id, "slug": page.slug, "message": "Seite gespeichert."})
            messages.success(request, "Seiteneinstellungen gespeichert.")
            _warn_if_reserved_nav_page(request, page)
        return redirect("site_kit:page_edit", pk=page.id)

    def _block_type_allowed(btype: str) -> bool:
        if btype == "rich_html" and not is_admin:
            return False
        if btype in ("program_hub", "annual_program"):
            return _site_feature_enabled("programs")
        if btype == "upcoming_events":
            return _site_feature_enabled("public_events")
        if btype == "news_feed":
            return _site_feature_enabled("public_news")
        if btype == "people_grid":
            return _site_feature_enabled("public_people")
        if btype == "artwork_gallery":
            return _site_feature_enabled("artworks")
        if btype == "newsletter_signup":
            return _site_feature_enabled("newsletter")
        if btype == "shop_catalog":
            return _site_feature_enabled("shop")
        if btype == "community_feed":
            return _site_feature_enabled("community")
        if btype in ("collection_list", "faq_list", "public_form", "photo_gallery"):
            return apps.is_installed("list_kit")
        if btype == "downloads":
            return apps.is_installed("domain_kit")
        if btype == "mood_finder":
            return apps.is_installed("apps.moodsticks") or apps.is_installed("moodsticks")
        return True

    visible_choices = [
        (k, lbl) for k, lbl in PageBlock.BLOCK_TYPE_CHOICES
        if _block_type_allowed(k)
    ]
    domain_roles = []
    domain_person_categories = []
    domain_list_categories = []
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Category, Role
            domain_roles = list(Role.objects.order_by("position", "name").values_list("name", flat=True))
            domain_person_categories = list(
                Category.for_purpose("person", "general").values_list("name", flat=True)
            )
            domain_list_categories = list(
                Category.for_purpose("list", "general").values("id", "name")
            )
        except Exception:
            pass
    cal_categories = []
    program_options = []
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarCategory, Program
            cal_categories = list(CalendarCategory.objects.order_by("name").values("id", "name"))
            program_options = list(Program.objects.filter(is_public=True).order_by("position", "title").values("slug", "title"))
        except Exception:
            pass
    form_collections = []
    gallery_collections = []
    faq_collections = []
    public_list_collections = []
    if apps.is_installed("list_kit"):
        try:
            from list_kit.models import Collection
            form_collections = list(
                Collection.objects.filter(
                    template__content_type="form_inbox",
                    is_public=True,
                    allow_public_submit=True,
                )
                .order_by("title")
                .values("slug", "title")
            )
            gallery_collections = list(
                Collection.objects.filter(
                    template__use_image=True,
                    is_public=True,
                )
                .order_by("title")
                .values("slug", "title")
            )
            faq_collections = list(
                Collection.objects.filter(
                    template__content_type="faq",
                    is_public=True,
                )
                .order_by("title")
                .values("slug", "title")
            )
            public_list_collections = list(
                Collection.objects.filter(is_public=True)
                .exclude(template__content_type="form_inbox")
                .exclude(template__is_internal_only=True)
                .exclude(template__slug="protokoll")
                .order_by("title")
                .values("slug", "title")
            )
        except Exception:
            pass
    public_events = []
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent
            public_events = list(CalendarEvent.objects.filter(is_public=True).order_by("-start_at").values("id", "title", "start_at")[:80])
        except Exception:
            pass
    public_persons = []
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Person
            public_persons = list(Person.objects.filter(is_public=True).order_by("last_name", "first_name")[:100])
        except Exception:
            pass
    quick_link_targets = [
        {
            "group": "Standard-Bereiche",
            "items": [
                {"label": "Startseite", "url": reverse("site_kit:home")},
                {"label": "News", "url": reverse("site_kit:news_list")},
                {"label": "Termine", "url": reverse("site_kit:events_list")},
                {"label": "Bilder & Galerie", "url": reverse("site_kit:images_hub")},
                {"label": "Angebote & Programme", "url": reverse("site_kit:annual_program")},
                {"label": "Dozenten & Team", "url": reverse("site_kit:lecturers_list")},
                {"label": "Anmeldung", "url": reverse("site_kit:event_registration")},
            ],
        },
        {
            "group": "Seiten",
            "items": [
                {"label": pg.title, "url": reverse("site_kit:page_detail", args=[pg.slug])}
                for pg in PublicPage.objects.filter(is_published=True)
                .exclude(slug__in=("news", "termine", "programm", "sys-bilder"))
                .exclude(slug__startswith="programm-")
            ],
        },
    ]
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import Program
            prog_items = [
                {"label": pr.title, "url": reverse("site_kit:program_detail", args=[pr.slug])}
                for pr in Program.objects.filter(is_public=True)
            ]
            if prog_items:
                quick_link_targets.insert(1, {"group": "Programme", "items": prog_items})
        except Exception:
            pass
    if form_collections:
        quick_link_targets.append({
            "group": "Formulare",
            "items": [
                {"label": fc["title"], "url": reverse("site_kit:public_form", args=[fc["slug"]])}
                for fc in form_collections
            ],
        })
    public_documents = []
    domain_doc_categories = []
    domain_doc_topics = []
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Category, Document
            for doc in Document.objects.filter(is_public=True).select_related("category").order_by("title", "-created_at")[:200]:
                public_documents.append({
                    "id": doc.id,
                    "title": doc.title,
                    "category": doc.category.name if doc.category else "",
                    "topic": doc.topic or "",
                    "filename": doc.file_name or (doc.file.name.rsplit("/", 1)[-1] if doc.file else doc.title),
                    "view_url": reverse("site_kit:public_doc_view", args=[doc.id]),
                })
            domain_doc_categories = list(Category.for_purpose("document", "general"))
            domain_doc_topics = list(getattr(Document, "TOPIC_CHOICES", []))
            if public_documents:
                quick_link_targets.append({
                    "group": "Öffentliche Dokumente (Vorschau)",
                    "items": [{"label": d["title"], "url": d["view_url"]} for d in public_documents],
                })
        except Exception:
            pass
    return render(request, "site_kit/page_editor.html", {
        "page": page,
        "blocks": page.blocks.all(),
        "block_choices": visible_choices,
        "col_choices": PageBlock.COL_SPAN_CHOICES,
        "is_admin": is_admin,
        "domain_roles": domain_roles,
        "domain_person_categories": domain_person_categories,
        "domain_list_categories": domain_list_categories,
        "domain_doc_categories": domain_doc_categories,
        "domain_doc_topics": domain_doc_topics,
        "public_documents": public_documents,
        "cal_categories": cal_categories,
        "program_options": program_options,
        "form_collections": form_collections,
        "gallery_collections": gallery_collections,
        "faq_collections": faq_collections,
        "public_list_collections": public_list_collections,
        "collection_fields_json": json.dumps(_build_collections_field_schema_map(), ensure_ascii=False),
        "public_events": public_events,
        "public_persons": public_persons,
        "quick_link_targets": quick_link_targets,
    })


def _get_public_domain_document_or_404(pk: int):
    if not apps.is_installed("domain_kit"):
        raise Http404()
    from domain_kit.models import Document
    return get_object_or_404(Document, pk=pk, is_public=True)


@xframe_options_sameorigin
def public_document_view(request, pk):
    import mimetypes
    from pathlib import Path
    from django.http import FileResponse
    doc = _get_public_domain_document_or_404(pk)
    if not doc.file:
        raise Http404("Keine Datei hinterlegt.")
    fname = doc.file_name or doc.file.name.rsplit("/", 1)[-1]
    if Path(fname).suffix.lower() in (".md", ".markdown"):
        from domain_kit.preview import is_editable_text_filename, read_editable_text, render_document_preview
        from domain_kit.views import can_edit_document, get_media_api_list_url, serialize_document_backups
        editable = bool(
            request.user.is_authenticated
            and is_editable_text_filename(fname)
            and can_edit_document(request.user, doc)
        )
        raw_content = ""
        with doc.file.open("rb") as fobj:
            res = render_document_preview(fobj, filename=fname, fallback_text=doc.extracted_text or "")
            if editable:
                raw_content = read_editable_text(fobj)
        ctx = _public_base_context(request)
        ctx.update({
            "doc": doc,
            "doc_filename": fname,
            "doc_ext": res.get("ext", ".md"),
            "preview_html": res.get("html", ""),
            "download_url": reverse("site_kit:public_doc_download", args=[doc.id]),
            "can_edit": editable,
            "edit_url": reverse("site_kit:public_doc_edit", args=[doc.id]) if editable else "",
            "media_api_url": get_media_api_list_url() if editable else "",
            "raw_content": raw_content if editable else "",
            "backups": serialize_document_backups(doc) if editable else [],
        })
        return render(request, "site_kit/document_reader.html", ctx)
    ctype, _ = mimetypes.guess_type(fname)
    ctype_l = (ctype or "").lower()
    is_safe_inline = ctype_l in (
        "application/pdf", "text/plain",
        "image/png", "image/jpeg", "image/gif", "image/webp",
        "audio/mpeg", "audio/wav", "audio/ogg", "video/mp4", "video/webm",
    )
    resp = FileResponse(doc.file.open("rb"), as_attachment=not is_safe_inline, filename=fname, content_type=ctype or "application/octet-stream")
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@xframe_options_sameorigin
def public_document_preview_view(request, pk):
    from django.http import JsonResponse
    from domain_kit.preview import is_editable_text_filename, read_editable_text, render_document_preview
    from domain_kit.views import can_edit_document, get_media_api_list_url, serialize_document_backups
    doc = _get_public_domain_document_or_404(pk)
    fname = doc.file_name or (doc.file.name.rsplit("/", 1)[-1] if doc.file else doc.title)
    editable = bool(
        request.user.is_authenticated
        and doc.file
        and is_editable_text_filename(fname)
        and can_edit_document(request.user, doc)
    )
    raw_content = ""
    fobj = doc.file.open("rb") if doc.file else None
    try:
        res = render_document_preview(fobj, filename=fname, fallback_text=doc.extracted_text or "")
        if editable and fobj:
            raw_content = read_editable_text(fobj)
    finally:
        if fobj:
            fobj.close()
    payload = {
        "status": "ok",
        "id": doc.id,
        "title": doc.title,
        "filename": fname,
        "view_url": reverse("site_kit:public_doc_view", args=[doc.id]) if doc.file else "",
        "download_url": reverse("site_kit:public_doc_download", args=[doc.id]) if doc.file else "",
        "can_edit": editable,
        **res,
    }
    if editable:
        payload["edit_url"] = reverse("site_kit:public_doc_edit", args=[doc.id])
        payload["raw_content"] = raw_content
        payload["backups"] = serialize_document_backups(doc)
        payload["media_api_url"] = get_media_api_list_url()
    return JsonResponse(payload)


def public_document_edit_content_view(request, pk):
    from django.http import JsonResponse
    from domain_kit.views import handle_document_edit_action
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Nur POST erlaubt."}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({"status": "error", "message": "Anmeldung erforderlich."}, status=403)
    doc = _get_public_domain_document_or_404(pk)
    return handle_document_edit_action(request, doc)


def public_document_download_view(request, pk):
    from django.http import FileResponse
    doc = _get_public_domain_document_or_404(pk)
    if not doc.file:
        raise Http404("Keine Datei hinterlegt.")
    fname = doc.file_name or doc.file.name.rsplit("/", 1)[-1]
    resp = FileResponse(doc.file.open("rb"), as_attachment=True, filename=fname)
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
