"""Helpers for duplicating PublicPages and managing reusable PageTemplates (DB + starter JSON files)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from django.conf import settings as django_settings
from django.utils.text import slugify

from .models import PageBlock, PageTemplate, PublicPage, SiteConfig

LAYOUT_KEYS = (
    "container_width",
    "page_margin",
    "block_header_style",
    "home_nav_mode",
    "home_nav_label",
)


def _safe_slug(value: str, fallback: str = "seiten-vorlage") -> str:
    raw = slugify(str(value or "").strip())
    raw = re.sub(r"[^a-z0-9_-]", "", raw)[:120]
    return raw or fallback


def get_starter_pages_dir() -> Path | None:
    """Return writable starter-django-nas/template/presets/pages dir if available."""
    try:
        from design_studio.presets import get_starter_presets_dir
        return get_starter_presets_dir("pages")
    except Exception:
        pass
    configured = str(getattr(django_settings, "STARTER_PRESETS_DIR", "") or "").strip()
    if configured:
        base = Path(configured)
        if base.exists() or base.parent.exists():
            return base / "pages"
        return None
    if getattr(django_settings, "DEBUG", False):
        base_dir = getattr(django_settings, "BASE_DIR", None)
        if base_dir:
            candidate = Path(base_dir).resolve().parent / "starter-django-nas" / "template" / "presets"
            if candidate.parent.is_dir():
                return candidate / "pages"
    return None


def get_app_pages_dir() -> Path | None:
    base_dir = getattr(django_settings, "BASE_DIR", None)
    if not base_dir:
        return None
    return Path(base_dir).resolve() / "presets" / "pages"


def duplicate_public_page(source_page: PublicPage, *, new_title: str = "", publish: bool = False) -> PublicPage:
    """Duplicate a PublicPage including all PageBlocks (preserving media refs & config_json)."""
    title = (new_title or f"{source_page.title} – Kopie").strip()[:160]
    base_slug = slugify(f"{source_page.slug}-kopie")[:160] or "seite-kopie"
    cand = base_slug
    idx = 2
    while PublicPage.objects.filter(slug=cand).exists():
        cand = f"{base_slug[:150]}-{idx}"
        idx += 1

    copy_page = PublicPage.objects.create(
        title=title,
        slug=cand,
        is_home=False,
        is_published=bool(publish),
        meta_description=source_page.meta_description,
        genre=source_page.genre,
        menu_order=source_page.menu_order + 5,
        show_in_nav=False,
    )
    for blk in source_page.blocks.all().order_by("position", "id"):
        PageBlock.objects.create(
            page=copy_page,
            block_type=blk.block_type,
            col_span=blk.col_span,
            title=blk.title,
            subtitle=blk.subtitle,
            body=blk.body,
            image=blk.image if blk.image else None,
            image_url=blk.image_url,
            media_asset=blk.media_asset,
            bg_image=blk.bg_image if blk.bg_image else None,
            bg_media_asset=blk.bg_media_asset,
            video_file=blk.video_file if blk.video_file else None,
            cta_label=blk.cta_label,
            cta_url=blk.cta_url,
            config_json=copy.deepcopy(blk.config_json) if isinstance(blk.config_json, dict) else {},
            position=blk.position,
            is_visible=blk.is_visible,
        )
    return copy_page


def serialize_page_blocks(page: PublicPage) -> list[dict]:
    items = []
    for blk in page.blocks.all().order_by("position", "id"):
        items.append({
            "block_type": blk.block_type,
            "col_span": blk.col_span,
            "title": blk.title,
            "subtitle": blk.subtitle,
            "body": blk.body,
            "image_url": blk.resolved_image_url or blk.image_url or "",
            "cta_label": blk.cta_label,
            "cta_url": blk.cta_url,
            "config_json": copy.deepcopy(blk.config_json) if isinstance(blk.config_json, dict) else {},
            "position": blk.position,
            "is_visible": blk.is_visible,
        })
    return items


def extract_site_layout(sc: SiteConfig | None = None) -> dict:
    sc = sc or SiteConfig.get_solo()
    data = {k: getattr(sc, k, "") for k in LAYOUT_KEYS}
    return data


def save_page_as_template(
    page: PublicPage,
    *,
    name: str,
    category: str = "startseite",
    description: str = "",
    include_layout: bool = True,
    save_to_starter: bool = False,
) -> tuple[PageTemplate, Path | None]:
    slug = _safe_slug(name)
    blocks = serialize_page_blocks(page)
    layout = extract_site_layout() if include_layout else {}
    if category not in dict(PageTemplate.CATEGORY_CHOICES):
        category = "startseite"
    tpl, _ = PageTemplate.objects.update_or_create(
        slug=slug,
        defaults={
            "name": name.strip()[:120],
            "category": category,
            "description": description.strip()[:240],
            "blocks_json": blocks,
            "layout_json": layout,
        },
    )
    starter_path = None
    if save_to_starter:
        starter_path = save_page_template_to_starter(tpl.slug, tpl.name, tpl.category, tpl.description, blocks, layout)
    return tpl, starter_path


def save_page_template_to_starter(
    slug: str,
    name: str,
    category: str,
    description: str,
    blocks: list[dict],
    layout: dict,
) -> Path | None:
    starter_dir = get_starter_pages_dir()
    if starter_dir is None:
        return None
    starter_dir.mkdir(parents=True, exist_ok=True)
    safe = _safe_slug(slug)
    payload = {
        "schema": "site_kit.page_template.v1",
        "name": name,
        "slug": safe,
        "category": category or "startseite",
        "description": description or "",
        "blocks": blocks,
        "layout": layout or {},
    }
    target = starter_dir / f"{safe}.json"
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def delete_page_template_file_in_starter(slug: str) -> bool:
    starter_dir = get_starter_pages_dir()
    if starter_dir is None:
        return False
    target = starter_dir / f"{_safe_slug(slug)}.json"
    if target.is_file():
        target.unlink()
        return True
    return False


def _load_file_page_templates() -> list[dict]:
    results = []
    seen = set()
    dirs = []
    app_dir = get_app_pages_dir()
    if app_dir and app_dir.is_dir():
        dirs.append((app_dir, False))
    starter_dir = get_starter_pages_dir()
    if starter_dir and starter_dir.is_dir() and (not app_dir or starter_dir.resolve() != app_dir.resolve()):
        dirs.append((starter_dir, True))

    for directory, is_starter_dir in dirs:
        for fp in sorted(directory.glob("*.json")):
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
                blocks = raw.get("blocks") if isinstance(raw.get("blocks"), list) else raw.get("blocks_json")
                if not isinstance(blocks, list):
                    continue
                slug = _safe_slug(raw.get("slug") or fp.stem, fp.stem)
                if slug in seen:
                    continue
                seen.add(slug)
                results.append({
                    "key": f"file:{slug}",
                    "slug": slug,
                    "name": str(raw.get("name") or slug).strip(),
                    "category": str(raw.get("category") or "startseite").strip(),
                    "description": str(raw.get("description") or "").strip(),
                    "blocks": blocks,
                    "layout": raw.get("layout") if isinstance(raw.get("layout"), dict) else (raw.get("layout_json") or {}),
                    "block_count": len(blocks),
                    "source": "file",
                    "deletable": is_starter_dir,
                })
            except Exception:
                continue
    return results


def list_all_page_templates() -> list[dict]:
    """Return combined DB PageTemplates + file-based starter page templates."""
    items = []
    db_slugs = set()
    try:
        for tpl in PageTemplate.objects.all():
            blocks = tpl.blocks_json if isinstance(tpl.blocks_json, list) else []
            db_slugs.add(tpl.slug)
            items.append({
                "key": f"db:{tpl.slug}",
                "slug": tpl.slug,
                "name": tpl.name,
                "category": tpl.category,
                "description": tpl.description or "",
                "blocks": blocks,
                "layout": tpl.layout_json if isinstance(tpl.layout_json, dict) else {},
                "block_count": len(blocks),
                "source": "db",
                "deletable": not tpl.is_builtin,
            })
    except Exception:
        pass
    for fp in _load_file_page_templates():
        if fp["slug"] not in db_slugs:
            items.append(fp)
    return items


def resolve_page_template(template_key: str) -> dict | None:
    key = str(template_key or "").strip()
    if not key:
        return None
    for item in list_all_page_templates():
        if item["key"] == key or item["slug"] == key:
            return item
    return None


def instantiate_page_from_template(
    template_key: str,
    *,
    title: str = "",
    is_home: bool = False,
    is_published: bool = True,
    replace_existing_home: bool = False,
    apply_layout: bool = True,
) -> PublicPage | None:
    """Create (or replace home) PublicPage + PageBlocks from a resolved PageTemplate."""
    tpl = resolve_page_template(template_key)
    if not tpl:
        return None

    page_title = (title or tpl["name"]).strip()[:160]
    if is_home and replace_existing_home:
        page = PublicPage.objects.filter(is_home=True).first()
        if page is None:
            page = PublicPage.objects.create(
                title=page_title,
                slug="start",
                is_home=True,
                is_published=is_published,
                show_in_nav=True,
                menu_order=1,
            )
        else:
            if title:
                page.title = page_title
            page.is_published = is_published
            page.save()
            page.blocks.all().delete()
    else:
        page = PublicPage.objects.create(
            title=page_title,
            is_home=is_home,
            is_published=is_published,
            show_in_nav=is_published,
            menu_order=1 if is_home else 20,
        )

    valid_types = {k for k, _ in PageBlock.BLOCK_TYPE_CHOICES}
    valid_spans = {k for k, _ in PageBlock.COL_SPAN_CHOICES}
    for idx, b in enumerate(tpl.get("blocks") or []):
        if not isinstance(b, dict):
            continue
        btype = b.get("block_type") if b.get("block_type") in valid_types else "text_image"
        try:
            cspan = int(b.get("col_span", 12))
        except Exception:
            cspan = 12
        if cspan not in valid_spans:
            cspan = 12
        img_url = str(b.get("image_url") or "").strip()
        # Only keep absolute http(s) URLs across different apps; local /media/... URLs might not exist on a fresh app
        if img_url and not img_url.startswith(("http://", "https://")):
            img_url = ""
        PageBlock.objects.create(
            page=page,
            block_type=btype,
            col_span=cspan,
            title=str(b.get("title") or "")[:180],
            subtitle=str(b.get("subtitle") or "")[:255],
            body=str(b.get("body") or ""),
            image_url=img_url,
            cta_label=str(b.get("cta_label") or "")[:80],
            cta_url=str(b.get("cta_url") or "")[:255],
            config_json=copy.deepcopy(b.get("config_json")) if isinstance(b.get("config_json"), dict) else {},
            position=int(b.get("position", (idx + 1) * 10)),
            is_visible=bool(b.get("is_visible", True)),
        )

    layout = tpl.get("layout") if isinstance(tpl.get("layout"), dict) else {}
    if apply_layout and layout:
        sc = SiteConfig.get_solo()
        changed = False
        for k in LAYOUT_KEYS:
            if k in layout and layout[k]:
                setattr(sc, k, layout[k])
                changed = True
        if changed:
            sc.save()

    return page


def serialize_page_template_json(tpl_dict: dict) -> str:
    payload = {
        "schema": "site_kit.page_template.v1",
        "name": tpl_dict["name"],
        "slug": tpl_dict["slug"],
        "category": tpl_dict.get("category", "startseite"),
        "description": tpl_dict.get("description", ""),
        "blocks": tpl_dict.get("blocks", []),
        "layout": tpl_dict.get("layout", {}),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def parse_page_template_json(raw_text: str) -> tuple[dict | None, str | None]:
    try:
        data = json.loads(raw_text)
    except Exception:
        return None, "Ungültiges JSON-Format."
    if not isinstance(data, dict):
        return None, "JSON muss ein Objekt sein."
    name = str(data.get("name") or "").strip()[:120]
    if not name:
        return None, "Kein Vorlagen-Name ('name') im JSON enthalten."
    blocks = data.get("blocks") if isinstance(data.get("blocks"), list) else data.get("blocks_json")
    if not isinstance(blocks, list):
        return None, "Keine Block-Liste ('blocks') gefunden."
    cat = str(data.get("category") or "startseite").strip()
    if cat not in dict(PageTemplate.CATEGORY_CHOICES):
        cat = "startseite"
    layout = data.get("layout") if isinstance(data.get("layout"), dict) else (data.get("layout_json") or {})
    return {
        "name": name,
        "slug": _safe_slug(data.get("slug") or name),
        "category": cat,
        "description": str(data.get("description") or "").strip()[:240],
        "blocks": blocks,
        "layout": layout if isinstance(layout, dict) else {},
    }, None
