import html
import json
import re
from urllib.parse import urljoin

from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, linebreaks, strip_tags
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from .models import NewsletterIssue, NewsletterSubscriber, SiteConfig
from .views import _editor_required, _has_site_editor_access, _public_base_context, _sanitize_rich_html


def _abs_url(request, path_or_url: str) -> str:
    raw = (path_or_url or "").strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://", "mailto:", "tel:")):
        return raw
    base = request.build_absolute_uri("/")
    return urljoin(base, raw.lstrip("/"))


def _get_email_branding(request, site_cfg: SiteConfig) -> dict:
    try:
        from design_studio.branding import get_branding_context
        b = dict(get_branding_context("email") or {})
    except Exception:
        b = {}
    org_name = (b.get("org_name") or site_cfg.site_name or "Verein").strip()
    logo_url = _abs_url(request, b.get("logo_url") or site_cfg.resolved_logo_url or "")
    primary_color = (b.get("primary_color") or "#0d6efd").strip()
    return {
        "org_name": org_name,
        "tagline": (b.get("tagline") or site_cfg.tagline or "").strip(),
        "primary_color": primary_color,
        "logo_url": logo_url,
        "email": (b.get("email") or site_cfg.contact_email or "").strip(),
        "phone": (b.get("phone") or "").strip(),
        "address": (b.get("address") or "").strip(),
        "website": (b.get("website") or request.build_absolute_uri("/").rstrip("/")).strip(),
        "footer_text": (b.get("footer_text") or site_cfg.footer_text or "").strip(),
    }


def _plain_excerpt(raw_text: str, max_chars: int = 240) -> str:
    raw = (raw_text or "").strip()
    if not raw:
        return ""
    txt = re.sub(r"<br\s*/?>|</(?:p|div|li|h[1-6])>", " ", raw, flags=re.I)
    txt = html.unescape(strip_tags(txt)).replace("\xa0", " ")
    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) > max_chars:
        txt = txt[: max_chars - 1].rstrip(" ,;:-") + "…"
    return txt


def _build_issue_render_context(request, issue: NewsletterIssue, *, unsubscribe_url: str = "", for_email: bool = True) -> dict:
    site_cfg = SiteConfig.get_solo()
    branding = _get_email_branding(request, site_cfg)
    online_url = request.build_absolute_uri(reverse("site_kit:newsletter_detail", args=[issue.slug]))
    archive_url = request.build_absolute_uri(reverse("site_kit:newsletter_archive"))

    # Intro HTML
    raw_intro = (issue.intro_html or "").strip()
    if raw_intro:
        if "<" in raw_intro and ">" in raw_intro:
            intro_html = _sanitize_rich_html(raw_intro)
        else:
            intro_html = linebreaks(escape(raw_intro))
    else:
        intro_html = ""

    # Selected News from list_kit
    news_items = []
    news_ids = [int(x) for x in (issue.selected_news_ids_json or []) if str(x).isdigit()]
    if news_ids and apps.is_installed("list_kit"):
        try:
            from list_kit.models import Entry
            by_id = {e.id: e for e in Entry.objects.filter(id__in=news_ids)}
            for nid in news_ids:
                e = by_id.get(nid)
                if not e:
                    continue
                img_url = ""
                if getattr(e, "resolved_image_url", ""):
                    img_url = _abs_url(request, e.resolved_image_url)
                elif getattr(e, "image", None):
                    try:
                        img_url = _abs_url(request, e.image.url)
                    except Exception:
                        pass
                slug = getattr(e, "slug", "") or str(e.id)
                url = _abs_url(request, reverse("site_kit:news_detail", args=[slug]))
                summary = _plain_excerpt(getattr(e, "summary", "") or getattr(e, "body", "") or getattr(e, "description", ""), 260)
                news_items.append({
                    "id": e.id,
                    "title": e.title,
                    "summary": summary,
                    "image_url": img_url,
                    "url": url,
                    "date": getattr(e, "published_at", None) or getattr(e, "created_at", None),
                })
        except Exception:
            pass

    # Selected Events from cal_kit (with live free seats)
    event_items = []
    event_ids = [int(x) for x in (issue.selected_event_ids_json or []) if str(x).isdigit()]
    event_notes = issue.event_notes_json if isinstance(issue.event_notes_json, dict) else {}
    if event_ids and apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent
            reg_counts = {}
            if apps.is_installed("list_kit"):
                from list_kit.models import Entry
                for ev_id in (
                    Entry.objects.filter(collection__template__slug="kurs-anmeldung")
                    .exclude(status__iexact="Abgelehnt")
                    .exclude(status__iexact="Abgesagt")
                    .values_list("custom_data_json__event_id", flat=True)
                ):
                    if ev_id:
                        reg_counts[str(ev_id)] = reg_counts.get(str(ev_id), 0) + 1
            by_id = {
                ev.id: ev
                for ev in CalendarEvent.objects.select_related("offering_template", "category").filter(id__in=event_ids)
            }
            for eid in event_ids:
                ev = by_id.get(eid)
                if not ev:
                    continue
                cnt = reg_counts.get(str(ev.id), 0)
                max_p = ev.max_participants or (ev.offering_template.max_participants if ev.offering_template else None)
                free_seats = max(0, max_p - cnt) if max_p else None
                img_url = _abs_url(request, getattr(ev, "resolved_image_url", "") or "")
                detail_url = _abs_url(request, reverse("site_kit:event_detail", args=[ev.id]))
                reg_url = _abs_url(request, f"{reverse('site_kit:event_registration')}?event={ev.id}") if ev.allow_registration else detail_url
                instructor = (
                    getattr(ev, "instructor_name", "")
                    or (ev.offering_template.instructor_name if ev.offering_template else "")
                )
                event_items.append({
                    "id": ev.id,
                    "title": ev.title,
                    "start_at": ev.start_at,
                    "end_at": ev.end_at,
                    "location": ev.location or (ev.offering_template.default_location if ev.offering_template else ""),
                    "instructor": instructor,
                    "free_seats": free_seats,
                    "note": (event_notes.get(str(ev.id)) or "").strip(),
                    "image_url": img_url,
                    "detail_url": detail_url,
                    "reg_url": reg_url,
                    "allow_registration": bool(ev.allow_registration),
                })
        except Exception:
            pass

    # Free Sections
    sections = []
    for sec in (issue.sections_json or []):
        if not isinstance(sec, dict):
            continue
        title = (sec.get("title") or "").strip()
        body = (sec.get("body") or "").strip()
        if not title and not body:
            continue
        body_html = linebreaks(escape(body)) if body else ""
        sections.append({
            "category": (sec.get("category") or "").strip(),
            "title": title,
            "body_html": body_html,
            "link_label": (sec.get("link_label") or "").strip(),
            "link_url": _abs_url(request, sec.get("link_url") or ""),
        })

    # Selected Documents / Flyers from domain_kit
    doc_items = []
    doc_ids = [int(x) for x in (issue.selected_doc_ids_json or []) if str(x).isdigit()]
    if doc_ids and apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Document
            by_id = {d.id: d for d in Document.objects.filter(id__in=doc_ids)}
            for did in doc_ids:
                d = by_id.get(did)
                if not d:
                    continue
                doc_items.append({
                    "id": d.id,
                    "title": d.title,
                    "url": _abs_url(request, reverse("site_kit:public_doc_download", args=[d.id])),
                })
        except Exception:
            pass

    # Auto Table of Contents
    toc_items = []
    if issue.show_toc:
        if news_items:
            toc_items.append("Rückblick & Aktuelles")
        if event_items:
            toc_items.append("Kurse & Termine")
        for s in sections:
            if s["title"]:
                toc_items.append(s["title"])
        if doc_items:
            toc_items.append("Flyer & Dokumente")

    sender_name = (issue.sender_name or "").strip() or f"Vorstand {branding['org_name']}"
    return {
        "issue": issue,
        "branding": branding,
        "site_cfg": site_cfg,
        "online_url": online_url,
        "archive_url": archive_url,
        "unsubscribe_url": unsubscribe_url,
        "for_email": for_email,
        "intro_html": intro_html,
        "news_items": news_items,
        "event_items": event_items,
        "sections": sections,
        "doc_items": doc_items,
        "toc_items": toc_items,
        "sender_name": sender_name,
    }


def _send_double_optin_mail(request, sub: NewsletterSubscriber):
    site_cfg = SiteConfig.get_solo()
    branding = _get_email_branding(request, site_cfg)
    confirm_url = request.build_absolute_uri(reverse("site_kit:newsletter_confirm", args=[sub.confirm_token]))
    subject = f"Bitte bestätigen Sie Ihre Newsletter-Anmeldung – {branding['org_name']}"
    html_body = render_to_string(
        "site_kit/email/newsletter_confirm.html",
        {"subscriber": sub, "branding": branding, "confirm_url": confirm_url},
    )
    text_body = (
        f"Hallo{' ' + sub.name if sub.name else ''},\n\n"
        f"vielen Dank für Ihr Interesse am Newsletter von {branding['org_name']}.\n"
        f"Bitte bestätigen Sie Ihre Anmeldung mit einem Klick auf folgenden Link:\n\n"
        f"{confirm_url}\n\n"
        f"Falls Sie sich nicht angemeldet haben, können Sie diese E-Mail einfach ignorieren.\n"
    )
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@localhost"),
        to=[sub.email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)


# ---------------------------------------------------------------------------
# Public Views: Archive, Online Issue, Subscribe, Confirm, Unsubscribe
# ---------------------------------------------------------------------------

def newsletter_archive_view(request):
    ctx = _public_base_context(request)
    issues = list(NewsletterIssue.objects.filter(status="sent").order_by("-sent_at", "-id")[:60])
    ctx.update({"issues": issues})
    return render(request, "site_kit/newsletter_archive.html", ctx)


def newsletter_detail_view(request, slug):
    issue = get_object_or_404(NewsletterIssue, slug=slug)
    is_editor = bool(request.user.is_authenticated and _has_site_editor_access(request.user))
    if issue.status != "sent" and not is_editor:
        raise Http404()
    ctx = _public_base_context(request)
    render_ctx = _build_issue_render_context(request, issue, unsubscribe_url="", for_email=False)
    ctx.update(render_ctx)
    ctx["is_draft_preview"] = issue.status != "sent"
    return render(request, "site_kit/newsletter_online.html", ctx)


@require_POST
def newsletter_subscribe_view(request):
    # Honeypot spam protection
    if (request.POST.get("_hp_website") or "").strip():
        return redirect("site_kit:newsletter_archive")
    raw_email = (request.POST.get("email") or "").strip().lower()[:180]
    raw_name = (request.POST.get("name") or "").strip()[:140]
    next_url = (request.POST.get("next") or "").strip()
    if not next_url.startswith("/"):
        next_url = reverse("site_kit:newsletter_archive")

    try:
        validate_email(raw_email)
    except ValidationError:
        messages.error(request, "Bitte geben Sie eine gültige E-Mail-Adresse ein.")
        return redirect(next_url)

    sub = NewsletterSubscriber.objects.filter(email__iexact=raw_email).first()
    if sub and sub.status == "active":
        messages.info(request, "Diese E-Mail-Adresse ist bereits für den Newsletter angemeldet.")
        return redirect(next_url)

    if sub:
        sub.name = raw_name or sub.name
        sub.status = "pending"
        sub.source = "web_optin"
        sub.unsubscribed_at = None
        sub.save(update_fields=["name", "status", "source", "unsubscribed_at"])
    else:
        sub = NewsletterSubscriber.objects.create(
            email=raw_email,
            name=raw_name,
            status="pending",
            source="web_optin",
        )
    try:
        _send_double_optin_mail(request, sub)
        messages.success(
            request,
            "Vielen Dank! Wir haben Ihnen eine Bestätigungs-E-Mail geschickt. Bitte klicken Sie dort auf den Link, um die Anmeldung abzuschließen.",
        )
    except Exception:
        messages.error(request, "Die Bestätigungs-E-Mail konnte gerade nicht versendet werden. Bitte versuchen Sie es später erneut.")
    return redirect(next_url)


def newsletter_confirm_view(request, token):
    sub = get_object_or_404(NewsletterSubscriber, confirm_token=token)
    sub.status = "active"
    sub.confirmed_at = timezone.now()
    sub.unsubscribed_at = None
    sub.save(update_fields=["status", "confirmed_at", "unsubscribed_at"])
    ctx = _public_base_context(request)
    ctx.update({
        "status_icon": "bi-check-circle-fill text-success",
        "status_title": "Newsletter-Anmeldung bestätigt",
        "status_message": f"Vielen Dank! Die Adresse {sub.email} erhält ab sofort unseren Newsletter. Sie können sich jederzeit mit einem Klick wieder abmelden.",
    })
    return render(request, "site_kit/newsletter_status.html", ctx)


def newsletter_unsubscribe_view(request, token):
    sub = get_object_or_404(NewsletterSubscriber, unsubscribe_token=token)
    sub.status = "unsubscribed"
    sub.unsubscribed_at = timezone.now()
    sub.save(update_fields=["status", "unsubscribed_at"])
    ctx = _public_base_context(request)
    ctx.update({
        "status_icon": "bi-envelope-slash-fill text-secondary",
        "status_title": "Vom Newsletter abgemeldet",
        "status_message": f"Die Adresse {sub.email} wurde dauerhaft aus unserem Newsletter-Verteiler entfernt.",
    })
    return render(request, "site_kit/newsletter_status.html", ctx)


# ---------------------------------------------------------------------------
# Editorial Management & Issue Composer Views
# ---------------------------------------------------------------------------

@_editor_required
def newsletter_manage_view(request):
    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()
        if action == "add_subscriber":
            raw_email = (request.POST.get("email") or "").strip().lower()[:180]
            raw_name = (request.POST.get("name") or "").strip()[:140]
            try:
                validate_email(raw_email)
            except ValidationError:
                messages.error(request, "Ungültige E-Mail-Adresse.")
                return redirect(f"{reverse('site_kit:newsletter_manage')}?tab=subscribers")
            sub = NewsletterSubscriber.objects.filter(email__iexact=raw_email).first()
            if sub:
                if sub.status == "unsubscribed":
                    messages.warning(request, f"{raw_email} hat sich abgemeldet (Opt-Out) und wurde nicht reaktiviert.")
                else:
                    sub.name = raw_name or sub.name
                    sub.status = "active"
                    sub.confirmed_at = sub.confirmed_at or timezone.now()
                    sub.save(update_fields=["name", "status", "confirmed_at"])
                    messages.success(request, f"{raw_email} aktiviert.")
            else:
                NewsletterSubscriber.objects.create(
                    email=raw_email,
                    name=raw_name,
                    status="active",
                    source="manual",
                    confirmed_at=timezone.now(),
                )
                messages.success(request, f"{raw_email} zum Verteiler hinzugefügt.")
            return redirect(f"{reverse('site_kit:newsletter_manage')}?tab=subscribers")
        elif action == "import_members" and apps.is_installed("domain_kit"):
            from domain_kit.models import Person
            cat_id = (request.POST.get("category_id") or "").strip()
            role_id = (request.POST.get("role_id") or "").strip()
            qs = Person.objects.exclude(email="").order_by("last_name", "first_name")
            if cat_id.isdigit():
                qs = qs.filter(category_id=int(cat_id))
            if role_id.isdigit():
                qs = qs.filter(roles__id=int(role_id)).distinct()
            added = 0
            skipped_optout = 0
            for p in qs:
                em = (p.email or "").strip().lower()[:180]
                if not em or "@" not in em:
                    continue
                existing = NewsletterSubscriber.objects.filter(email__iexact=em).first()
                if existing:
                    if existing.status == "unsubscribed":
                        skipped_optout += 1
                    continue
                NewsletterSubscriber.objects.create(
                    email=em,
                    name=(p.full_name or "")[:140],
                    status="active",
                    source="member_import",
                    person_ref=f"person:{p.id}",
                    confirmed_at=timezone.now(),
                )
                added += 1
            msg = f"{added} Empfänger aus der Personenliste übernommen."
            if skipped_optout:
                msg += f" ({skipped_optout} bereits abgemeldete Adressen wurden respektiert.)"
            messages.success(request, msg)
            return redirect(f"{reverse('site_kit:newsletter_manage')}?tab=subscribers")
        elif action == "delete_subscriber":
            sub = get_object_or_404(NewsletterSubscriber, pk=request.POST.get("subscriber_id"))
            sub.delete()
            messages.success(request, "Abonnent gelöscht.")
            return redirect(f"{reverse('site_kit:newsletter_manage')}?tab=subscribers")

    active_tab = (request.GET.get("tab") or "issues").strip()
    if active_tab not in ("issues", "subscribers"):
        active_tab = "issues"
    issues = list(NewsletterIssue.objects.all())
    subscribers = list(NewsletterSubscriber.objects.all()[:500])
    active_count = NewsletterSubscriber.objects.filter(status="active").count()
    pending_count = NewsletterSubscriber.objects.filter(status="pending").count()
    unsub_count = NewsletterSubscriber.objects.filter(status="unsubscribed").count()

    person_categories = []
    person_roles = []
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Category, PersonRole
            person_categories = list(Category.objects.filter(purpose="person").order_by("name"))
            person_roles = list(PersonRole.objects.all().order_by("name"))
        except Exception:
            pass

    return render(
        request,
        "site_kit/newsletter_manage.html",
        {
            "active_tab": active_tab,
            "issues": issues,
            "subscribers": subscribers,
            "active_count": active_count,
            "pending_count": pending_count,
            "unsub_count": unsub_count,
            "person_categories": person_categories,
            "person_roles": person_roles,
            "has_domain_kit": apps.is_installed("domain_kit"),
        },
    )


def _get_picker_options():
    news_options = []
    if apps.is_installed("list_kit"):
        try:
            from list_kit.models import Entry
            qs = Entry.objects.filter(is_public=True).order_by("-created_at", "-id")[:30]
            news_options = list(qs)
        except Exception:
            pass

    event_options = []
    if apps.is_installed("cal_kit"):
        try:
            from cal_kit.models import CalendarEvent
            now = timezone.now()
            qs = (
                CalendarEvent.objects.select_related("offering_template", "category")
                .filter(is_public=True, end_at__gte=now)
                .order_by("start_at")[:40]
            )
            event_options = list(qs)
        except Exception:
            pass

    doc_options = []
    if apps.is_installed("domain_kit"):
        try:
            from domain_kit.models import Document
            doc_options = list(Document.objects.filter(is_public=True).order_by("-created_at", "-id")[:40])
        except Exception:
            pass

    return news_options, event_options, doc_options


@_editor_required
def newsletter_editor_view(request, pk=None):
    issue = get_object_or_404(NewsletterIssue, pk=pk) if pk else None
    site_cfg = SiteConfig.get_solo()
    branding = _get_email_branding(request, site_cfg)
    default_sender = f"Vorstand {branding['org_name']}"

    if request.method == "POST":
        action = (request.POST.get("action") or "save").strip()
        if not issue:
            issue = NewsletterIssue()
        issue.subject = (request.POST.get("subject") or "Newsletter").strip()[:200]
        issue.preheader = (request.POST.get("preheader") or "").strip()[:220]
        issue.sender_name = (request.POST.get("sender_name") or "").strip()[:140]
        issue.greeting = (request.POST.get("greeting") or "").strip()[:200]
        issue.intro_html = (request.POST.get("intro_html") or "").strip()
        issue.show_toc = request.POST.get("show_toc") == "on"
        issue.quote_text = (request.POST.get("quote_text") or "").strip()
        issue.closing_text = (request.POST.get("closing_text") or "Herzliche Grüße").strip()[:180]
        issue.selected_news_ids_json = [int(x) for x in request.POST.getlist("news_ids") if str(x).isdigit()]
        issue.selected_event_ids_json = [int(x) for x in request.POST.getlist("event_ids") if str(x).isdigit()]
        issue.selected_doc_ids_json = [int(x) for x in request.POST.getlist("doc_ids") if str(x).isdigit()]

        ev_notes = {}
        for eid in issue.selected_event_ids_json:
            note = (request.POST.get(f"event_note_{eid}") or "").strip()[:200]
            if note:
                ev_notes[str(eid)] = note
        issue.event_notes_json = ev_notes

        raw_sections = (request.POST.get("sections_json") or "[]").strip()
        try:
            parsed_sec = json.loads(raw_sections)
            clean_sec = []
            if isinstance(parsed_sec, list):
                for s in parsed_sec:
                    if not isinstance(s, dict):
                        continue
                    t = (s.get("title") or "").strip()[:160]
                    b = (s.get("body") or "").strip()
                    if not t and not b:
                        continue
                    clean_sec.append({
                        "category": (s.get("category") or "").strip()[:60],
                        "title": t,
                        "body": b,
                        "link_label": (s.get("link_label") or "").strip()[:80],
                        "link_url": (s.get("link_url") or "").strip()[:300],
                    })
            issue.sections_json = clean_sec
        except Exception:
            pass

        issue.save()

        if action == "send_test":
            test_email = (request.POST.get("test_email") or getattr(request.user, "email", "") or "").strip()
            try:
                validate_email(test_email)
            except ValidationError:
                messages.error(request, "Bitte eine gültige Test-E-Mail-Adresse angeben.")
                return redirect("site_kit:newsletter_editor", pk=issue.pk)
            dummy_unsub = request.build_absolute_uri(reverse("site_kit:newsletter_archive"))
            render_ctx = _build_issue_render_context(request, issue, unsubscribe_url=dummy_unsub, for_email=True)
            html_body = render_to_string("site_kit/email/newsletter_issue.html", render_ctx)
            text_body = _plain_excerpt(html_body, 12000)
            try:
                msg = EmailMultiAlternatives(
                    subject=f"[TEST] {issue.subject}",
                    body=text_body,
                    from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@localhost"),
                    to=[test_email],
                )
                msg.attach_alternative(html_body, "text/html")
                msg.send(fail_silently=False)
                messages.success(request, f"Test-E-Mail an {test_email} versendet.")
            except Exception as exc:
                messages.error(request, f"Test-Versand fehlgeschlagen: {exc}")
            return redirect("site_kit:newsletter_editor", pk=issue.pk)

        if action == "send_now":
            recipients = list(NewsletterSubscriber.objects.filter(status="active").order_by("id"))
            if not recipients:
                messages.warning(request, "Keine aktiven Abonnenten im Verteiler vorhanden.")
                return redirect("site_kit:newsletter_editor", pk=issue.pk)
            sent_ok = 0
            sent_fail = 0
            from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@localhost")
            for sub in recipients:
                unsub_url = request.build_absolute_uri(reverse("site_kit:newsletter_unsubscribe", args=[sub.unsubscribe_token]))
                render_ctx = _build_issue_render_context(request, issue, unsubscribe_url=unsub_url, for_email=True)
                html_body = render_to_string("site_kit/email/newsletter_issue.html", render_ctx)
                text_body = _plain_excerpt(html_body, 12000)
                try:
                    msg = EmailMultiAlternatives(
                        subject=issue.subject,
                        body=text_body,
                        from_email=from_email,
                        to=[sub.email],
                        headers={"List-Unsubscribe": f"<{unsub_url}>"},
                    )
                    msg.attach_alternative(html_body, "text/html")
                    msg.send(fail_silently=False)
                    sent_ok += 1
                except Exception:
                    sent_fail += 1
            snap_ctx = _build_issue_render_context(request, issue, unsubscribe_url="", for_email=False)
            issue.rendered_snapshot_html = render_to_string("site_kit/email/newsletter_issue.html", snap_ctx)
            issue.status = "sent"
            issue.sent_at = timezone.now()
            issue.sent_count = sent_ok
            issue.failed_count = sent_fail
            issue.save(update_fields=["rendered_snapshot_html", "status", "sent_at", "sent_count", "failed_count"])
            messages.success(request, f"Newsletter versendet: {sent_ok} erfolgreich, {sent_fail} fehlgeschlagen.")
            return redirect("site_kit:newsletter_manage")

        messages.success(request, "Newsletter-Entwurf gespeichert.")
        return redirect("site_kit:newsletter_editor", pk=issue.pk)

    news_options, event_options, doc_options = _get_picker_options()
    active_sub_count = NewsletterSubscriber.objects.filter(status="active").count()
    return render(
        request,
        "site_kit/newsletter_editor.html",
        {
            "issue": issue,
            "default_sender": default_sender,
            "news_options": news_options,
            "event_options": event_options,
            "doc_options": doc_options,
            "selected_news_ids": set(issue.selected_news_ids_json or []) if issue else set(),
            "selected_event_ids": set(issue.selected_event_ids_json or []) if issue else set(),
            "selected_doc_ids": set(issue.selected_doc_ids_json or []) if issue else set(),
            "event_notes": (issue.event_notes_json or {}) if issue else {},
            "sections_json_str": json.dumps(issue.sections_json or [], ensure_ascii=False) if issue else "[]",
            "active_sub_count": active_sub_count,
            "default_test_email": getattr(request.user, "email", "") or "",
        },
    )


@_editor_required
@xframe_options_sameorigin
def newsletter_preview_iframe_view(request, pk):
    issue = get_object_or_404(NewsletterIssue, pk=pk)
    dummy_unsub = request.build_absolute_uri(reverse("site_kit:newsletter_archive"))
    render_ctx = _build_issue_render_context(request, issue, unsubscribe_url=dummy_unsub, for_email=True)
    html_body = render_to_string("site_kit/email/newsletter_issue.html", render_ctx)
    return HttpResponse(html_body)


@_editor_required
@require_POST
def newsletter_duplicate_view(request, pk):
    src = get_object_or_404(NewsletterIssue, pk=pk)
    dup = NewsletterIssue.objects.create(
        subject=f"{src.subject[:185]} (Kopie)",
        preheader=src.preheader,
        sender_name=src.sender_name,
        greeting=src.greeting,
        intro_html=src.intro_html,
        show_toc=src.show_toc,
        selected_news_ids_json=list(src.selected_news_ids_json or []),
        selected_event_ids_json=list(src.selected_event_ids_json or []),
        event_notes_json=dict(src.event_notes_json or {}),
        sections_json=list(src.sections_json or []),
        selected_doc_ids_json=list(src.selected_doc_ids_json or []),
        quote_text=src.quote_text,
        closing_text=src.closing_text,
        status="draft",
    )
    messages.success(request, f"Ausgabe als Entwurf „{dup.subject}“ kopiert.")
    return redirect("site_kit:newsletter_editor", pk=dup.pk)


@_editor_required
@require_POST
def newsletter_delete_view(request, pk):
    issue = get_object_or_404(NewsletterIssue, pk=pk)
    issue.delete()
    messages.success(request, "Newsletter-Ausgabe gelöscht.")
    return redirect("site_kit:newsletter_manage")
