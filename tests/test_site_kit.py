import atexit
import os
import shutil
import sys
import tempfile

import django
from django.conf import settings
from django.core.management import call_command
from django.test import Client, TestCase

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV_ROOT = os.path.dirname(BASE_DIR)
for name in ("", "django-design-studio", "list-django-kit", "cal-django-kit", "domain-django-kit"):
    p = os.path.join(DEV_ROOT, name) if name else BASE_DIR
    if p not in sys.path and os.path.isdir(p):
        sys.path.insert(0, p)

if not settings.configured:
    _TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="site_kit_test_media_")
    atexit.register(shutil.rmtree, _TEST_MEDIA_ROOT, ignore_errors=True)
    settings.configure(
        DEBUG=True,
        MEDIA_ROOT=_TEST_MEDIA_ROOT,
        SECRET_KEY="test-site-kit",
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        INSTALLED_APPS=[
            "django.contrib.auth",
            "django.contrib.contenttypes",
            "django.contrib.sessions",
            "django.contrib.messages",
            "django.contrib.staticfiles",
            "design_studio",
            "list_kit",
            "cal_kit",
            "domain_kit",
            "site_kit",
        ],
        MIDDLEWARE=[
            "django.contrib.sessions.middleware.SessionMiddleware",
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
            "django.contrib.auth.middleware.AuthenticationMiddleware",
            "django.contrib.messages.middleware.MessageMiddleware",
        ],
        ROOT_URLCONF="tests.test_site_kit",
        TEMPLATES=[{
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "APP_DIRS": True,
            "OPTIONS": {
                "context_processors": [
                    "django.template.context_processors.request",
                    "django.contrib.auth.context_processors.auth",
                    "django.contrib.messages.context_processors.messages",
                    "design_studio.context_processors.theme_context",
                ],
            },
        }],
        STATIC_URL="/static/",
        USE_TZ=True,
        TIME_ZONE="Europe/Berlin",
    )
    django.setup()

from django.contrib.auth import get_user_model
from django.urls import include, path, reverse
from django.utils import timezone
from datetime import timedelta
from cal_kit.models import CalendarEvent
from domain_kit.models import Person
from list_kit.models import Collection, Entry, ListTemplate
from site_kit.models import PageBlock, PublicPage, SiteConfig

urlpatterns = [
    path("lists/", include("list_kit.urls")),
    path("calendar/", include("cal_kit.urls")),
    path("domain/", include("domain_kit.urls")),
    path("design/", include("design_studio.urls")),
    path("", include("site_kit.urls")),
]


class SiteKitTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.staff = User.objects.create_user(username="admin", password="pw", is_staff=True)
        self.client = Client()

    def test_no_missing_migrations(self):
        call_command("makemigrations", "site_kit", check=True, dry_run=True, verbosity=0)

    def test_public_pages_news_events_legal_sitemap_and_rss(self):
        SiteConfig.objects.create(pk=1, site_name="SV Test e.V.", imprint_text="Musterstr. 1", privacy_text="DSGVO Info")
        home = PublicPage.objects.create(title="Startseite", slug="start", is_home=True, is_published=True)
        PageBlock.objects.create(page=home, block_type="hero", title="Willkommen beim SV Test", cta_label="News", cta_url="/news/", position=1)
        PageBlock.objects.create(page=home, block_type="news_feed", title="Aktuelles", position=2)
        PageBlock.objects.create(page=home, block_type="upcoming_events", title="Termine", position=3)
        PageBlock.objects.create(page=home, block_type="people_grid", title="Vorstand", position=4)

        news_tpl = ListTemplate.objects.create(name="News", slug="news", content_type="news")
        news_col = Collection.objects.create(title="Vereinsnews", template=news_tpl, owner=self.staff, is_public=True)
        entry = Entry.objects.create(collection=news_col, title="Sommerfest 2026", notes="**Alle** sind eingeladen!", visibility="public")

        now = timezone.now()
        CalendarEvent.objects.create(user=self.staff, title="Jahreshauptversammlung", start_at=now + timedelta(days=3), end_at=now + timedelta(days=3, hours=2), is_public=True)
        Person.objects.create(first_name="Max", last_name="Vorstand", job_title="1. Vorsitzender", is_public=True)

        r_home = self.client.get(reverse("site_kit:home"))
        self.assertEqual(r_home.status_code, 200)
        self.assertContains(r_home, "Willkommen beim SV Test")
        self.assertContains(r_home, "Sommerfest 2026")
        self.assertContains(r_home, "Jahreshauptversammlung")
        self.assertContains(r_home, "Max")
        self.assertContains(r_home, f'<a href="{reverse("site_kit:imprint")}">')
        self.assertContains(r_home, f'<a href="{reverse("site_kit:privacy")}">')
        self.assertContains(r_home, f'<a href="{reverse("site_kit:news_rss")}">')

        r_news = self.client.get(reverse("site_kit:news_detail", args=[entry.slug]))
        self.assertEqual(r_news.status_code, 200)
        self.assertContains(r_news, "<strong>Alle</strong>")

        self.assertEqual(self.client.get(reverse("site_kit:events_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:imprint")).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:privacy")).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:sitemap")).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:robots")).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:news_rss")).status_code, 200)

    def test_staff_manage_page_and_block_crud(self):
        self.client.force_login(self.staff)
        c_resp = self.client.post(reverse("site_kit:page_create"), {"title": "Abteilungen", "is_published": "on", "show_in_nav": "on"})
        self.assertEqual(c_resp.status_code, 302)
        p = PublicPage.objects.get(title="Abteilungen")
        b_resp = self.client.post(reverse("site_kit:page_edit", args=[p.id]), {
            "action": "add_block",
            "block_type": "text_image",
            "title": "Fußball",
            "body": "Training dienstags",
        })
        self.assertRedirects(b_resp, reverse("site_kit:page_edit", args=[p.id]))
        self.assertTrue(p.blocks.filter(title="Fußball").exists())
        d_resp = self.client.post(reverse("site_kit:page_delete", args=[p.id]))
        self.assertEqual(d_resp.status_code, 302)
        self.assertFalse(PublicPage.objects.filter(pk=p.id).exists())

    def test_text_image_block_supports_uploaded_image_and_url(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Bildtest", slug="bildtest", is_published=True)
        img = SimpleUploadedFile("demo.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", content_type="image/png")
        b_resp = self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "text_image",
                "title": "Mit Bild",
                "body": "Beschreibung",
                "image": img,
            },
        )
        self.assertRedirects(b_resp, reverse("site_kit:page_edit", args=[p.id]))
        block = p.blocks.get(title="Mit Bild")
        self.assertTrue(bool(block.image))
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, block.resolved_image_url)

    def test_events_list_filters_by_public_calendar_category(self):
        from datetime import timedelta
        from django.utils import timezone
        from cal_kit.models import CalendarCategory, CalendarEvent

        now = timezone.now()
        cat_events = CalendarCategory.objects.create(user=self.staff, name="Veranstaltungen", color_state=1, is_shared=True)
        cat_courses = CalendarCategory.objects.create(user=self.staff, name="Kurse", color_state=2, is_shared=True)
        CalendarEvent.objects.create(
            user=self.staff,
            title="Sommerfest",
            start_at=now + timedelta(days=2),
            end_at=now + timedelta(days=2, hours=3),
            category=cat_events,
            is_public=True,
        )
        CalendarEvent.objects.create(
            user=self.staff,
            title="Yoga-Kurs",
            start_at=now + timedelta(days=3),
            end_at=now + timedelta(days=3, hours=1),
            category=cat_courses,
            is_public=True,
            recurrence_rule="weekly",
        )
        all_resp = self.client.get(reverse("site_kit:events_list"))
        self.assertEqual(all_resp.status_code, 200)
        self.assertContains(all_resp, "Sommerfest")
        self.assertContains(all_resp, "Yoga-Kurs")
        self.assertContains(all_resp, "Veranstaltungen")
        self.assertContains(all_resp, "Kurse")

        filtered_resp = self.client.get(reverse("site_kit:events_list") + f"?kalender={cat_courses.pk}")
        self.assertEqual(filtered_resp.status_code, 200)
        self.assertContains(filtered_resp, "Yoga-Kurs")
        self.assertNotContains(filtered_resp, "Sommerfest")

    def test_events_list_bundles_related_sessions_into_course_group(self):
        from cal_kit.models import CalendarCategory, CalendarEvent
        from site_kit.models import SiteConfig
        from site_kit.views import _bundle_event_items

        cfg = SiteConfig.get_solo()
        cfg.events_show_description = True
        cfg.save(update_fields=["events_show_description"])

        now = timezone.now()
        cat = CalendarCategory.objects.create(user=self.staff, name="Kurse", color_state=2, is_shared=True)
        dates = [{"date": (now + timedelta(days=d)).strftime("%Y-%m-%d"), "start": "18:00", "end": "20:00"} for d in (3, 10, 31)]
        ev_course = CalendarEvent.objects.create(
            user=self.staff, title="Aquarell-Kurs", category=cat, is_public=True,
            description="<p>Lichtdurchflutetes&nbsp;Aquarell &amp; Maltechniken</p>",
            start_at=now + timedelta(days=3), end_at=now + timedelta(days=3, hours=2),
            recurrence_rule="custom", custom_dates_json=dates,
        )
        CalendarEvent.objects.create(
            user=self.staff, title="Einzelabend", category=cat, is_public=True,
            start_at=now + timedelta(days=5), end_at=now + timedelta(days=5, hours=2),
        )
        resp = self.client.get(reverse("site_kit:events_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "site-ev-course")
        self.assertContains(resp, "3 Termine")
        self.assertContains(resp, "Einzelabend")
        detail_url = reverse("site_kit:event_detail", args=[ev_course.id])
        self.assertContains(resp, f'<a href="{detail_url}" class="text-decoration-none text-reset">Aquarell-Kurs</a>')
        self.assertContains(resp, "Lichtdurchflutetes Aquarell")
        self.assertNotContains(resp, "&amp;nbsp;")
        self.assertEqual(resp.content.decode().count("site-ev-course-toggle collapsed"), 1)

        ev = CalendarEvent.objects.get(title="Aquarell-Kurs")
        payload = lambda s: {"event": ev, "title": ev.title, "start_at": s, "end_at": s + timedelta(hours=1), "all_day": False,
                             "location": "", "description": "", "image_url": "", "category": None, "instructor_name": "",
                             "allow_registration": False, "max_participants": None, "reg_count": 0, "is_full": False, "seats_left": None}
        one = _bundle_event_items([payload(now + timedelta(days=1))], now=now)
        self.assertFalse(one[0].get("is_course"))
        many = _bundle_event_items([payload(now - timedelta(days=7)), payload(now + timedelta(days=2)), payload(now + timedelta(days=30))], now=now)
        self.assertEqual(len(many), 1)
        self.assertEqual(many[0]["total_count"], 3)
        self.assertEqual(many[0]["upcoming_count"], 2)
        self.assertEqual(many[0]["next_session"]["start_at"], now + timedelta(days=2))

    def test_past_events_cannot_be_registered_in_list_detail_or_form(self):
        from cal_kit.models import CalendarCategory, CalendarEvent

        now = timezone.now()
        cat = CalendarCategory.objects.create(user=self.staff, name="Kurse", color_state=2, is_shared=True)
        past_single = CalendarEvent.objects.create(
            user=self.staff, title="Vergangener Workshop", category=cat, is_public=True,
            allow_registration=True, max_participants=10,
            start_at=now - timedelta(days=14), end_at=now - timedelta(days=14) + timedelta(hours=2),
        )
        past_dates = [{"date": (now - timedelta(days=d)).strftime("%Y-%m-%d"), "start": "18:00", "end": "20:00"} for d in (20, 10)]
        past_course = CalendarEvent.objects.create(
            user=self.staff, title="Vergangener Kurs", category=cat, is_public=True,
            allow_registration=True, max_participants=10,
            start_at=now - timedelta(days=20), end_at=now - timedelta(days=20) + timedelta(hours=2),
            recurrence_rule="custom", custom_dates_json=past_dates,
        )
        future_single = CalendarEvent.objects.create(
            user=self.staff, title="Kommender Workshop", category=cat, is_public=True,
            allow_registration=True, max_participants=10,
            start_at=now + timedelta(days=5), end_at=now + timedelta(days=5, hours=2),
        )
        mixed_dates = [
            {"date": (now - timedelta(days=10)).strftime("%Y-%m-%d"), "start": "18:00", "end": "20:00"},
            {"date": (now + timedelta(days=7)).strftime("%Y-%m-%d"), "start": "18:00", "end": "20:00"},
        ]
        mixed_course = CalendarEvent.objects.create(
            user=self.staff, title="Laufender Kurs", category=cat, is_public=True,
            allow_registration=True, max_participants=10,
            start_at=now - timedelta(days=10), end_at=now - timedelta(days=10) + timedelta(hours=2),
            recurrence_rule="custom", custom_dates_json=mixed_dates,
        )

        # Year-filtered list includes past + future events
        list_resp = self.client.get(reverse("site_kit:events_list") + f"?jahr={now.year}")
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, "Bereits stattgefunden")
        reg_url = reverse("site_kit:event_registration")
        self.assertNotContains(list_resp, f"{reg_url}?event={past_single.id}")
        self.assertNotContains(list_resp, f"{reg_url}?event={past_course.id}")
        self.assertContains(list_resp, f"{reg_url}?event={future_single.id}")
        self.assertContains(list_resp, f"{reg_url}?event={mixed_course.id}")

        # Event detail blocks registration for past events, allows for running/future
        det_past = self.client.get(reverse("site_kit:event_detail", args=[past_single.id]))
        self.assertContains(det_past, "Bereits stattgefunden")
        self.assertNotContains(det_past, f"{reg_url}?event={past_single.id}")

        det_mixed = self.client.get(reverse("site_kit:event_detail", args=[mixed_course.id]))
        self.assertContains(det_mixed, f"{reg_url}?event={mixed_course.id}")

        # Direct registration page blocks past events
        reg_past = self.client.get(f"{reg_url}?event={past_single.id}")
        self.assertEqual(reg_past.status_code, 200)
        self.assertContains(reg_past, "bereits stattgefunden")
        self.assertNotContains(reg_past, 'name="event_id"')

        reg_mixed = self.client.get(f"{reg_url}?event={mixed_course.id}")
        self.assertEqual(reg_mixed.status_code, 200)
        self.assertNotContains(reg_mixed, "bereits stattgefunden")

    def test_redakteur_can_manage_pages_without_is_staff_and_cannot_edit_site_config(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group

        User = get_user_model()
        red_grp, _ = Group.objects.get_or_create(name="Redakteur")
        mem_grp, _ = Group.objects.get_or_create(name="Mitglied / Portal")
        red = User.objects.create_user(username="red_u", password="pw", is_staff=False)
        red.groups.add(red_grp)
        mem = User.objects.create_user(username="mem_u", password="pw", is_staff=False)
        mem.groups.add(mem_grp)

        self.client.force_login(mem)
        self.assertEqual(self.client.get(reverse("site_kit:manage")).status_code, 403)
        home_mem = self.client.get(reverse("site_kit:home"))
        self.assertContains(home_mem, "Mitgliederbereich")

        self.client.force_login(red)
        m_resp = self.client.get(reverse("site_kit:manage"))
        self.assertEqual(m_resp.status_code, 200)
        c_resp = self.client.post(reverse("site_kit:page_create"), {"title": "Redakteur-Seite", "is_published": "on"})
        self.assertEqual(c_resp.status_code, 302)
        self.assertTrue(PublicPage.objects.filter(title="Redakteur-Seite").exists())
        cfg_resp = self.client.post(reverse("site_kit:manage"), {"site_name": "Hack"})
        self.assertEqual(cfg_resp.status_code, 403)

    def test_lecturers_vita_courses_and_event_registration_capacity(self):
        from datetime import timedelta
        from django.utils import timezone
        from cal_kit.models import CalendarEvent
        from domain_kit.models import Person
        from list_kit.models import Collection, Entry
        from list_kit.services import seed_default_templates

        now = timezone.now()
        doz = Person.objects.create(
            first_name="Erika",
            last_name="Muster",
            is_public=True,
            website="https://erika.example.com",
            bio="Erfahrene Kursleiterin.\n- Zertifizierte Trainerin\n- 10 Jahre Praxis",
        )
        past_ev = CalendarEvent.objects.create(
            user=self.staff,
            title="Grundkurs 2025",
            start_at=now - timedelta(days=30),
            end_at=now - timedelta(days=30, hours=-2),
            is_public=True,
            instructor_ref=f"person:{doz.id}",
            instructor_name=doz.full_name,
        )
        future_ev = CalendarEvent.objects.create(
            user=self.staff,
            title="Aufbaukurs Python",
            start_at=now + timedelta(days=10),
            end_at=now + timedelta(days=10, hours=2),
            is_public=True,
            instructor_ref=f"person:{doz.id}",
            instructor_name=doz.full_name,
            allow_registration=True,
            max_participants=1,
        )
        tpls = {t.slug: t for t in seed_default_templates()}
        col = Collection.objects.create(
            title="Kursanmeldungen",
            template=tpls["kurs-anmeldung"],
            owner=self.staff,
            is_public=True,
            allow_public_submit=True,
        )
        Entry.objects.create(
            collection=col,
            title="Anmeldung 1",
            custom_data_json={"event_id": str(future_ev.id), "absender_email": "teilnehmer@example.com"},
        )

        r_doz = self.client.get(reverse("site_kit:lecturers_list"))
        self.assertEqual(r_doz.status_code, 200)
        self.assertContains(r_doz, "https://erika.example.com")
        self.assertContains(r_doz, "<li>Zertifizierte Trainerin</li>", html=True)
        self.assertContains(r_doz, "Grundkurs 2025")
        self.assertContains(r_doz, "Aufbaukurs Python")

        r_ev = self.client.get(reverse("site_kit:events_list"))
        self.assertContains(r_ev, "Ausgebucht (1/1)")
        r_reg = self.client.get(reverse("site_kit:event_registration") + f"?event={future_ev.id}")
        self.assertContains(r_reg, "Automatische Warteliste")

    def test_grid_flat_block_wysiwyg_sanitizing_and_logo_upload(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group
        from django.core.files.uploadedfile import SimpleUploadedFile

        User = get_user_model()
        red_grp, _ = Group.objects.get_or_create(name="Redakteur")
        red = User.objects.create_user(username="red_layout", password="pw", is_staff=False)
        red.groups.add(red_grp)

        p = PublicPage.objects.create(title="Layouttest", slug="layouttest", is_published=True)

        # Redakteur cannot add rich_html
        self.client.force_login(red)
        r_forbid = self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {"action": "add_block", "block_type": "rich_html", "body": "<p>Test</p>"},
        )
        self.assertEqual(r_forbid.status_code, 403)

        # Staff adds rich_html (with unsafe script/style) + flat 6/12 block
        self.client.force_login(self.staff)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "rich_html",
                "col_span": "6",
                "style_variant": "flat",
                "layout_fields_present": "1",
                "title": "HTML Box",
                "body": '<p class="text-primary" style="position:fixed; background-image:url(javascript:alert(1))" onclick="alert(1)">Hallo</p><script>bad()</script>',
            },
        )
        rich_b = p.blocks.get(title="HTML Box")
        self.assertEqual(rich_b.col_span, 6)
        self.assertEqual(rich_b.style_variant, "flat")
        self.assertIn('class="text-primary"', rich_b.body)
        self.assertNotIn("<script>", rich_b.body)
        self.assertNotIn("style=", rich_b.body)
        self.assertNotIn("onclick=", rich_b.body)

        # Redakteur CAN update text in existing rich_html block, CANNOT delete it
        self.client.force_login(red)
        r_edit = self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "edit_block",
                "block_id": rich_b.id,
                "title": "HTML Box",
                "body": '<p class="text-primary">Geändert</p>',
            },
        )
        self.assertEqual(r_edit.status_code, 302)
        rich_b.refresh_from_db()
        self.assertIn("Geändert", rich_b.body)
        self.assertEqual(
            self.client.post(
                reverse("site_kit:page_edit", args=[p.id]),
                {"action": "delete_block", "block_id": rich_b.id},
            ).status_code,
            403,
        )

        # Staff uploads logo
        self.client.force_login(self.staff)
        logo = SimpleUploadedFile("logo.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", content_type="image/png")
        self.client.post(reverse("site_kit:manage"), {"site_name": "TestVerein", "logo": logo, "container_width": "wide"})
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "col-lg-6")
        self.assertContains(pub, "container-xxl")
        self.assertContains(pub, "logo")

    def test_hero_image_shape_aspect_solid_and_people_role_filter(self):
        from domain_kit.models import Category, Person, Role

        r_vor = Role.objects.create(name="Vorstand")
        r_doz = Role.objects.create(name="Dozent")
        c_art = Category.objects.create(name="Kunst", purpose="person")
        p_vor = Person.objects.create(first_name="Viktor", last_name="Vorstand", is_public=True, category=c_art)
        p_vor.roles.add(r_vor)
        p_doz = Person.objects.create(first_name="Dora", last_name="Dozentin", is_public=True)
        p_doz.roles.add(r_doz)

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="DesignTest", slug="designtest", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "hero",
                "style_variant": "solid",
                "image_shape": "square",
                "image_aspect": "landscape",
                "image_url": "https://example.com/hero.jpg",
                "title": "Hero Solid",
            },
        )
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "people_grid",
                "role_filter": "Vorstand",
                "category_filter": "Kunst",
                "title": "Unser Vorstand",
            },
        )
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "rounded-0")
        self.assertContains(pub, "aspect-ratio: 16 / 9")
        self.assertContains(pub, "backdrop-filter: none")
        self.assertContains(pub, "Viktor")
        self.assertNotContains(pub, "Dora")

    def test_system_pages_news_and_termine_can_be_edited_with_blocks(self):
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("site_kit:system_page_edit", args=["termine"]))
        self.assertEqual(resp.status_code, 302)
        p = PublicPage.objects.get(slug="termine")
        self.assertFalse(p.show_in_nav)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {"action": "add_block", "block_type": "hero", "title": "Willkommen bei unseren Terminen"},
        )
        ev_page = self.client.get(reverse("site_kit:events_list"))
        self.assertContains(ev_page, "Willkommen bei unseren Terminen")

    def test_redakteur_cockpit_and_quick_news(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group
        from list_kit.models import Entry

        User = get_user_model()
        red_grp, _ = Group.objects.get_or_create(name="Redakteur")
        red = User.objects.create_user(username="red_cockpit", password="pw", is_staff=False)
        red.groups.add(red_grp)

        self.client.force_login(red)
        r_get = self.client.get(reverse("site_kit:cockpit"))
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, "Redaktions-Cockpit")

        r_post = self.client.post(
            reverse("site_kit:cockpit"),
            {"action": "quick_news", "title": "Cockpit Eilmeldung", "notes": "Text"},
        )
        self.assertEqual(r_post.status_code, 302)
        self.assertTrue(Entry.objects.filter(title="Cockpit Eilmeldung").exists())

    def test_rich_html_preserves_color_link_in_editor_and_stats_bar_renders(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="BlockTest", slug="blocktest", is_published=True)

        # Add rich_html block with inline color, link, and unsafe style attempt
        r_rich = self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "rich_html",
                "col_span": "12",
                "title": "Farbtest",
                "body": '<p><span style="color: #e11d48; background-image: url(javascript:alert(1))">Rot</span> <a href="https://example.org">Link</a></p>',
            },
        )
        self.assertEqual(r_rich.status_code, 302)
        rb = PageBlock.objects.get(page=p, block_type="rich_html")
        self.assertIn("color: #e11d48", rb.body)
        self.assertNotIn("javascript:", rb.body)
        self.assertIn('href="https://example.org"', rb.body)

        # Add stats_bar & public_form without extra config
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {"action": "add_block", "block_type": "stats_bar", "col_span": "12", "body": "42 | Mitglieder"},
        )
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {"action": "add_block", "block_type": "public_form", "col_span": "12", "title": "Kontaktformular"},
        )

        # Editor modal must include Link, color picker, and style-insert
        ed = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertContains(ed, f'data-wysiwyg-toolbar="edit-{rb.id}"')
        self.assertContains(ed, f'data-style-insert="edit-{rb.id}"')
        self.assertContains(ed, 'data-cmd-color="foreColor"')

        # Public page renders color, stats_bar, and public_form fallback/form
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "color: #e11d48")
        self.assertContains(pub, "42")
        self.assertContains(pub, "Mitglieder")
        self.assertContains(pub, "Kontaktformular")

    def test_person_detail_and_annual_program_views_and_pdf(self):
        from cal_kit.models import CalendarEvent, OfferingTemplate
        from domain_kit.models import Person

        p = Person.objects.create(
            first_name="Ursula",
            last_name="Wolke",
            job_title="Aquarell-Dozentin",
            bio="Studium der Malerei.\n- Schwerpunkt Landschaft",
            is_public=True,
        )
        r_pers = self.client.get(reverse("site_kit:person_detail", args=[p.id]))
        self.assertEqual(r_pers.status_code, 200)
        self.assertContains(r_pers, "Ursula Wolke")
        self.assertContains(r_pers, "Schwerpunkt Landschaft")

        tpl = OfferingTemplate.objects.create(
            user=self.staff,
            title="Aquarellkurs",
            instructor_ref=f"person:{p.id}",
            instructor_name="Ursula Wolke",
            description="Lichtdurchflutetes Aquarell.",
            fee_amount=35,
            show_in_program=True,
        )
        CalendarEvent.objects.create(
            user=self.staff,
            offering_template=tpl,
            title="Aquarellkurs",
            start_at=timezone.now() + timedelta(days=10),
            end_at=timezone.now() + timedelta(days=10, hours=3),
            is_public=True,
            allow_registration=True,
        )

        prog = self.client.get(reverse("site_kit:program_detail", args=["jahresprogramm"]))
        self.assertEqual(prog.status_code, 200)
        self.assertContains(prog, "Aquarellkurs")
        self.assertContains(prog, reverse("site_kit:person_detail", args=[p.id]))

        pdf_r = self.client.get(reverse("site_kit:annual_program_pdf"))
        self.assertEqual(pdf_r.status_code, 200)

    def test_people_grid_photo_width_style_and_compact_mode(self):
        from domain_kit.models import Person

        Person.objects.create(
            first_name="Klara",
            last_name="Vorstand",
            job_title="1. Vorsitzende",
            bio="Lange Vita die im Kompaktmodus nicht erscheint.",
            is_public=True,
        )
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Team", slug="team-grid", is_published=True)
        r = self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "people_grid",
                "col_span": "12",
                "title": "Vorstand",
                "people_layout_present": "1",
                "layout_fields_present": "1",
                "person_col_span": "6",
                "person_card_style": "horizontal",
                "show_photos": "on",
                "compact": "on",
            },
        )
        self.assertEqual(r.status_code, 302)
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "col-md-6")
        self.assertContains(pub, "bi-person-fill")
        self.assertContains(pub, "Klara Vorstand")
        self.assertNotContains(pub, "Lange Vita die im Kompaktmodus nicht erscheint.")

    def test_news_archive_shows_expired_news_and_link_from_news_list(self):
        from list_kit.models import Collection, Entry
        from list_kit.services import seed_default_templates

        seed_default_templates()
        from list_kit.models import ListTemplate
        tpl = ListTemplate.objects.filter(content_type="news").first()
        col = Collection.objects.create(title="News", template=tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=col, title="Frische News", visibility="public")
        old_e = Entry.objects.create(
            collection=col,
            title="Alte News",
            visibility="public",
            expires_at=timezone.now() - timedelta(days=2),
        )

        r_list = self.client.get(reverse("site_kit:news_list"))
        self.assertContains(r_list, "Frische News")
        self.assertNotContains(r_list, "Alte News")
        self.assertContains(r_list, reverse("site_kit:news_archive"))

        r_arch = self.client.get(reverse("site_kit:news_archive"))
        self.assertContains(r_arch, "Alte News")
        self.assertNotContains(r_arch, "Frische News")

        r_det = self.client.get(reverse("site_kit:news_detail", args=[old_e.slug]))
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, "Archivierte Meldung")

    def test_video_and_photo_gallery_blocks(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from domain_kit.models import Person
        from list_kit.models import Collection, Entry, EntryImage, ListTemplate
        from list_kit.services import seed_default_templates

        seed_default_templates()
        tpl = ListTemplate.objects.get(slug="fotoalbum")
        col = Collection.objects.create(title="Vernissage", template=tpl, owner=self.staff, is_public=True)
        entry = Entry.objects.create(collection=col, title="Eröffnung", visibility="public")
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        img = EntryImage.objects.create(
            entry=entry,
            image=SimpleUploadedFile("vernissage.png", tiny_png, content_type="image/png"),
            caption="Saalansicht",
        )
        pers = Person.objects.create(first_name="Max", last_name="Maler", is_public=True)

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Medien", slug="medien", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "video",
                "col_span": "12",
                "title": "Atelier-Video",
                "video_url": "https://youtu.be/dQw4w9WgXcQ",
            },
        )
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "photo_gallery",
                "col_span": "12",
                "title": "Impressionen",
                "collection_slug": col.slug,
                "gallery_layout": "grid",
                "gallery_cols": "3",
                "linked_person_id": str(pers.id),
            },
        )

        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "youtube-nocookie.com/embed/dQw4w9WgXcQ")
        self.assertContains(pub, "loadPrivacyVideo")
        self.assertContains(pub, "Saalansicht")
        self.assertContains(pub, "Max Maler")
        self.assertContains(pub, "thumbs.scrollTo")
        self.assertNotContains(pub, "tb.scrollIntoView")
        # Default gallery carousel autoplay is OFF (manual)
        gal_blk = p.blocks.filter(block_type="photo_gallery").first()
        gal_blk.config_json = {**(gal_blk.config_json or {}), "gallery_layout": "carousel"}
        gal_blk.save(update_fields=["config_json"])
        pub_car = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub_car, 'data-bs-ride="false"')
        img.image.delete(save=False)

    def test_multi_programs_crud_blocks_nav_and_public_views(self):
        from cal_kit.models import OfferingTemplate, Program

        self.client.force_login(self.staff)
        r_create = self.client.post(
            reverse("site_kit:program_manage"),
            {
                "action": "create",
                "title": "Kinderferienprogramm",
                "description": "Kreative Ferientage für Kinder",
                "card_mode": "compact_uniform",
                "show_in_nav": "on",
                "is_public": "on",
                "is_featured": "on",
                "position": "10",
            },
        )
        self.assertEqual(r_create.status_code, 302)
        prog = Program.objects.get(title="Kinderferienprogramm")
        self.assertEqual(prog.slug, "kinderferienprogramm")
        self.assertTrue(prog.is_featured)

        OfferingTemplate.objects.create(
            user=self.staff,
            title="Regulärer Malkurs",
            show_in_program=True,
            is_active=True,
        )
        OfferingTemplate.objects.create(
            user=self.staff,
            title="Ferien-Töpfern",
            program=prog,
            show_in_program=True,
            is_active=True,
        )
        OfferingTemplate.objects.create(
            user=self.staff,
            title="Archiv-Ferienkurs",
            program=prog,
            show_in_program=True,
            is_active=False,
        )

        # Hub page at /programm/ shows featured program & link to /programm/standard/
        r_hub = self.client.get(reverse("site_kit:annual_program"))
        self.assertEqual(r_hub.status_code, 200)
        self.assertContains(r_hub, "Angebote &amp; Programme")
        self.assertContains(r_hub, "Kinderferienprogramm")
        self.assertContains(r_hub, "/programm/standard/")
        # Sub-program sits under parent_key='programm' (dropdown) so top nav is not overloaded
        from site_kit.views import get_web_menu_studio_context
        nav_map = {item["key"]: item for item in get_web_menu_studio_context()["web_menu_studio_items"]}
        self.assertEqual(nav_map["program:kinderferienprogramm"]["parent_key"], "programm")

        # Hub layout switching (carousel, compact, cards_small)
        for layout_mode in ("carousel", "compact", "cards_small"):
            self.client.post(
                reverse("site_kit:program_manage"),
                {"action": "set_hub_layout", "program_hub_layout": layout_mode},
            )
            r_hl = self.client.get(reverse("site_kit:annual_program"))
            self.assertContains(r_hl, f'data-hub-layout="{layout_mode}"')

        # /programm/standard/ redirects to /programm/jahresprogramm/ showing default offerings
        r_std = self.client.get(reverse("site_kit:program_standard"), follow=True)
        self.assertEqual(r_std.status_code, 200)
        self.assertContains(r_std, "Regulärer Malkurs")
        self.assertNotContains(r_std, "Ferien-Töpfern")

        # Custom program shows only its active offerings + compact_uniform + description
        r_prog = self.client.get(reverse("site_kit:program_detail", args=[prog.slug]))
        self.assertEqual(r_prog.status_code, 200)
        self.assertContains(r_prog, "Ferien-Töpfern")
        self.assertContains(r_prog, "Kreative Ferientage für Kinder")
        self.assertContains(r_prog, 'data-card-mode="compact_uniform"')
        self.assertNotContains(r_prog, "Regulärer Malkurs")
        self.assertNotContains(r_prog, "Archiv-Ferienkurs")

        # PDF view for custom program
        r_pdf = self.client.get(reverse("site_kit:program_detail_pdf", args=[prog.slug]))
        self.assertEqual(r_pdf.status_code, 200)

        # Blocks page creation for custom program
        r_blk = self.client.get(reverse("site_kit:program_blocks_edit", args=[prog.id]))
        self.assertEqual(r_blk.status_code, 302)
        self.assertTrue(PublicPage.objects.filter(slug="programm-kinderferienprogramm").exists())

        # /seite/programm-<slug>/ redirects to /programm/<slug>/ and is hidden from normal pages list in manage
        r_redir = self.client.get(reverse("site_kit:page_detail", args=["programm-kinderferienprogramm"]))
        self.assertRedirects(r_redir, reverse("site_kit:program_detail", args=["kinderferienprogramm"]), fetch_redirect_response=False)
        r_mgr = self.client.get(reverse("site_kit:manage"))
        self.assertNotContains(r_mgr, "/seite/programm-kinderferienprogramm/")

        # Renaming program title & slug updates URL and associated PublicPage
        self.client.post(
            reverse("site_kit:program_manage"),
            {
                "action": "update",
                "program_id": str(prog.id),
                "title": "Ferienprogramm Sommer",
                "slug": "ferien-sommer",
                "card_mode": "compact_uniform",
                "show_in_nav": "on",
                "is_public": "on",
                "is_featured": "on",
                "position": "10",
            },
        )
        prog.refresh_from_db()
        self.assertEqual(prog.slug, "ferien-sommer")
        self.assertTrue(PublicPage.objects.filter(slug="programm-ferien-sommer").exists())
        r_new = self.client.get(reverse("site_kit:program_detail", args=["ferien-sommer"]))
        self.assertEqual(r_new.status_code, 200)
        self.assertContains(r_new, "Ferien-Töpfern")
        self.assertContains(r_new, 'href="/programm/ferien-sommer/"')

    def test_events_list_settings_hide_description_by_default_and_group_toggle(self):
        from cal_kit.models import CalendarEvent

        CalendarEvent.objects.create(
            user=self.staff,
            title="Atelier-Abend",
            description="Ganz langer Beschreibungstext der nur bei Bedarf gezeigt wird.",
            start_at=timezone.now() + timedelta(days=3),
            end_at=timezone.now() + timedelta(days=3, hours=2),
            is_public=True,
        )
        r_def = self.client.get(reverse("site_kit:events_list"))
        self.assertContains(r_def, "Atelier-Abend")
        self.assertNotContains(r_def, "Ganz langer Beschreibungstext")

        self.client.force_login(self.staff)
        self.client.post(
            reverse("site_kit:manage"),
            {
                "action": "save_events_settings",
                "events_layout": "cards",
                "events_image_position": "none",
                "events_show_description": "on",
            },
        )
        r_on = self.client.get(reverse("site_kit:events_list"))
        self.assertContains(r_on, "Ganz langer Beschreibungstext")
        self.assertContains(r_on, "Kommende Termine")

    def test_people_grid_multi_filters_and_matrix_image_position(self):
        from domain_kit.models import Category, Person, Role

        r_vor = Role.objects.create(name="Vorstand")
        r_bei = Role.objects.create(name="Beirat")
        r_mit = Role.objects.create(name="Mitglied")
        c_kun = Category.objects.create(name="Kunst", purpose="person")
        c_mus = Category.objects.create(name="Musik", purpose="person")

        p1 = Person.objects.create(first_name="Anna", last_name="Vor", category=c_kun, is_public=True)
        p1.roles.add(r_vor)
        p2 = Person.objects.create(first_name="Ben", last_name="Bei", category=c_mus, is_public=True)
        p2.roles.add(r_bei)
        p3 = Person.objects.create(first_name="Carl", last_name="Mit", category=c_kun, is_public=True)
        p3.roles.add(r_mit)

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Team Matrix", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "people_grid",
                "people_layout_present": "1",
                "role_filters": ["Vorstand", "Beirat"],
                "category_filters": ["Kunst", "Musik"],
                "person_card_style": "horizontal",
                "image_position": "bottom-left",
                "title": "Team",
            },
        )
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "Anna Vor")
        self.assertContains(pub, "Ben Bei")
        self.assertNotContains(pub, "Carl Mit")
        self.assertContains(pub, "flex-column-reverse")

        # Edit form exposes domain_person_categories and edit_block saves wrap/full_footer/limit/size
        edit_get = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertContains(edit_get, 'name="category_filters" value="Kunst"')
        self.assertContains(edit_get, 'name="category_filters" value="Musik"')
        blk = p.blocks.first()
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "edit_block",
                "block_id": blk.id,
                "layout_fields_present": "1",
                "image_options_present": "1",
                "people_layout_present": "1",
                "role_filters": ["Vorstand", "Beirat"],
                "category_filters": ["Kunst", "Musik"],
                "image_position": "middle-right",
                "image_size": "lg",
                "image_wrap": "on",
                "full_footer": "on",
                "show_photos": "on",
                "limit": "1",
                "title": "Team",
            },
        )
        pub2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub2, "float-md-end")
        self.assertContains(pub2, "card-footer")
        self.assertContains(pub2, "128px")
        self.assertContains(pub2, "Ben Bei")
        self.assertNotContains(pub2, "Anna Vor")

    def test_col_span_9_and_design_studio_bootstrap_semantic_vars(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Grid 9/12", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {"action": "add_block", "block_type": "news_feed", "col_span": "9", "title": "News 9/12"},
        )
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "col-lg-9")
        for role in ("primary", "secondary", "success", "info", "warning", "danger"):
            self.assertContains(pub, f"--bs-{role}-rgb:")

    def test_news_feed_compact_single_line_and_image_fit(self):
        from list_kit.models import Collection, Entry
        from list_kit.services import seed_default_templates

        tpl = next(t for t in seed_default_templates() if t.slug == "news-aktuelles")
        col = Collection.objects.create(title="News", slug="news-compact-test", template=tpl, owner=self.staff, is_public=True)
        long_text = "A" * 130
        Entry.objects.create(
            collection=col,
            title="Kurze Meldung",
            notes=f"<p>{long_text}</p>",
            image_url="https://example.com/hochformat.jpg",
            visibility="public",
            created_by=self.staff,
        )

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="News Kompakt", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "news_feed",
                "news_options_present": "1",
                "news_density": "compact",
                "news_image_fit": "contain",
                "show_news_images": "on",
                "title": "Kompakt News",
            },
        )
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "Details ansehen")
        self.assertContains(pub, "object-fit-contain")
        self.assertNotContains(pub, long_text)

        blk = p.blocks.first()
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "edit_block",
                "block_id": str(blk.id),
                "block_type": "news_feed",
                "news_options_present": "1",
                "news_density": "single_line",
                "title": "Einzeilig News",
            },
        )
        pub2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub2, "Kurze Meldung")
        self.assertContains(pub2, "Details ansehen")
        self.assertNotContains(pub2, "hochformat.jpg")

    def test_quick_links_block_internal_external_icons_and_layouts(self):
        import json

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Schnellzugriffe", is_published=True)
        links = [
            {"label": "Termine", "subtitle": "Alle Events", "url": "/termine/", "icon": "bi-calendar-event", "accent": "primary", "new_tab": False},
            {"label": "Partner", "subtitle": "", "url": "https://example.org", "icon": "bi-box-arrow-up-right", "accent": "success", "new_tab": True},
        ]
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "quick_links",
                "quick_links_present": "1",
                "links_layout": "grid_3",
                "links_style": "cards",
                "show_icons": "on",
                "quick_links_json": json.dumps(links),
                "title": "Direkt zu",
            },
        )
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "Direkt zu")
        self.assertContains(pub, "bi-calendar-event")
        self.assertContains(pub, 'href="https://example.org"')
        self.assertContains(pub, 'target="_blank"')
        self.assertContains(pub, "col-lg-4")

        blk = p.blocks.first()
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "edit_block",
                "block_id": str(blk.id),
                "block_type": "quick_links",
                "quick_links_present": "1",
                "links_layout": "inline",
                "links_style": "pills",
                "quick_links_json": json.dumps(links),
                "title": "Direkt zu",
            },
        )
        pub2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub2, "btn-outline-success")
        self.assertNotContains(pub2, "bi-calendar-event")

    def test_public_events_list_year_filter(self):
        from cal_kit.models import CalendarEvent

        CalendarEvent.objects.create(
            user=self.staff,
            title="Frühjahrsfest 2027",
            start_at="2027-04-15T14:00Z",
            end_at="2027-04-15T17:00Z",
            is_public=True,
        )
        r_2027 = self.client.get(reverse("site_kit:events_list") + "?jahr=2027")
        self.assertEqual(r_2027.status_code, 200)
        self.assertContains(r_2027, "Frühjahrsfest 2027")
        self.assertContains(r_2027, "?jahr=2027")

    def test_public_form_route_and_quick_link_targets_include_mitgliedsantrag(self):
        from list_kit.models import Collection
        from list_kit.services import seed_default_templates

        tpl = next(t for t in seed_default_templates() if t.slug == "mitgliedsantrag")
        tpl.description = "An: {{ vereinsname }}\n{{ bankverbindungen }}"
        tpl.save(update_fields=["description"])
        Collection.objects.get_or_create(
            slug="mitgliedsantrag",
            defaults={"title": "Mitgliedsantrag", "template": tpl, "owner": self.staff, "is_public": True, "allow_public_submit": True},
        )
        from design_studio.models import BrandingProfile
        BrandingProfile.objects.update_or_create(pk=1, defaults={"org_name": "Kunstverein Test e.V.", "iban": "DE1234567890", "bic": "TESTBIC"})
        r_form = self.client.get(reverse("site_kit:public_form", args=["mitgliedsantrag"]))
        self.assertEqual(r_form.status_code, 200)
        self.assertContains(r_form, "Mitgliedsantrag")
        self.assertContains(r_form, "Kunstverein Test e.V.")
        self.assertContains(r_form, "DE1234567890")
        self.assertContains(r_form, "Formular drucken")

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Start Test", is_published=True)
        r_ed = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertEqual(r_ed.status_code, 200)
        self.assertContains(r_ed, "/formular/mitgliedsantrag/")

    def test_block_editor_shows_remove_image_and_clears_image_and_bg_image(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Bild Entfernen", is_published=True)
        blk = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Hero",
            image_url="https://example.com/hero.jpg",
            config_json={"bg_image_url": "https://example.com/bg.jpg"},
        )
        r_ed = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertContains(r_ed, f'id="editRemoveImg-{blk.id}"')
        self.assertContains(r_ed, f'id="rmBgImg{blk.id}"')

        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "edit_block",
                "block_id": str(blk.id),
                "block_type": "hero",
                "title": "Hero",
                "remove_image": "1",
                "remove_bg_image": "1",
            },
        )
        blk.refresh_from_db()
        self.assertEqual(blk.resolved_image_url, "")
        self.assertEqual(blk.config_json.get("bg_image_url", ""), "")

    def test_block_bg_image_renders_for_all_style_variants(self):
        p = PublicPage.objects.create(title="BG Styles", is_published=True)
        for style in ("card", "solid", "flat", "subtle", "primary"):
            PageBlock.objects.all().delete()
            PageBlock.objects.create(
                page=p,
                block_type="hero",
                title=f"Hero {style}",
                config_json={"style_variant": style, "bg_image_url": "https://example.com/banner.jpg", "bg_overlay": "dark"},
            )
            pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
            self.assertContains(pub, "https://example.com/banner.jpg")

    def test_collection_list_block_and_entry_detail_security(self):
        from list_kit.models import Collection, Entry
        from list_kit.services import seed_default_templates

        tpl_map = {t.slug: t for t in seed_default_templates()}
        pub_col = Collection.objects.create(title="Projekte", slug="projekte-pub", template=tpl_map["aufgabenliste"], owner=self.staff, is_public=True)
        e_pub = Entry.objects.create(
            collection=pub_col,
            title="Skulpturenpark",
            notes="<p>" + ("B" * 130) + "</p>",
            image_url="https://example.com/park.jpg",
            visibility="team",
            created_by=self.staff,
        )
        e_priv = Entry.objects.create(collection=pub_col, title="Geheim", visibility="private", created_by=self.staff)

        inbox_col = Collection.objects.create(title="Anträge", slug="antraege-sec", template=tpl_map["mitgliedsantrag"], owner=self.staff, is_public=True)
        e_inbox = Entry.objects.create(collection=inbox_col, title="Vertraulicher Antrag", created_by=self.staff)

        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Listen Block", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "collection_list",
                "collection_slug": "projekte-pub",
                "news_options_present": "1",
                "news_layout": "grid",
                "news_density": "compact",
                "news_image_fit": "contain",
                "show_news_images": "on",
                "title": "Unsere Projekte",
            },
        )
        self.client.logout()
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "Skulpturenpark")
        self.assertContains(pub, "Details ansehen")
        self.assertContains(pub, "object-fit-contain")
        self.assertNotContains(pub, "Geheim")

        self.assertEqual(self.client.get(reverse("site_kit:collection_entry_detail", args=[e_pub.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:collection_entry_detail", args=[e_priv.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("site_kit:collection_entry_detail", args=[e_inbox.id])).status_code, 404)

        # Full mode also renders Details ansehen button
        p_full = PublicPage.objects.create(title="CLFull", is_published=True)
        PageBlock.objects.create(page=p_full, block_type="collection_list", title="Listen", config_json={"collection_slug": "projekte-pub", "news_density": "full"})
        self.assertContains(self.client.get(reverse("site_kit:page_detail", args=[p_full.slug])), "Details ansehen")

        # Entry detail respects template cover_image (3x3 position, wrap, full_footer)
        tpl = e_pub.collection.template
        tpl.use_cover_image = True
        tpl.ui_style_json = {
            "cover_image": {
                "position": "middle-right",
                "shape": "circle",
                "aspect": "square",
                "size": "md",
                "wrap": True,
                "full_footer": True,
            }
        }
        tpl.save()
        e_pub.image_url = "https://example.org/bild.jpg"
        e_pub.url = "https://example.org/details"
        e_pub.url_label = "Zur Projektseite"
        e_pub.save()
        detail_res = self.client.get(reverse("site_kit:collection_entry_detail", args=[e_pub.id]))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "float-md-end")
        self.assertContains(detail_res, "rounded-circle")
        self.assertContains(detail_res, "card-footer")
        self.assertContains(detail_res, "Zur Projektseite")

    def test_public_form_renders_radio_select_and_multiselect_options(self):
        from list_kit.models import Collection, ListTemplate

        tpl = ListTemplate.objects.create(
            name="Mitgliedsantrag Optionen",
            slug="mitgliedsantrag-opts-tpl",
            description="Aufnahme in den [[ORG_NAME]].",
            content_type="form_inbox",
            custom_fields_json=[
                {
                    "key": "mitgliedsart",
                    "label": "Mitgliedschaft (bitte wählen)",
                    "type": "radio",
                    "options": "Aktives Mitglied (62 Euro), Fördermitglied (31 Euro), Familienmitglied (93 Euro)",
                    "zone": "body",
                    "show_on_card": True,
                    "section": "Mitgliedschaft",
                },
                {
                    "key": "nachname",
                    "label": "Name",
                    "type": "text",
                    "options": "",
                    "zone": "hidden",
                    "show_on_card": False,
                    "width": "half",
                },
                {
                    "key": "portal_zugang",
                    "label": "Portal-Zugang gewünscht?",
                    "type": "select",
                    "options": "Ja, Nein",
                    "zone": "body",
                    "show_on_card": True,
                },
                {
                    "key": "interessen",
                    "label": "Interessen",
                    "type": "multiselect",
                    "options": "Malerei, Grafik",
                    "zone": "body",
                    "show_on_card": True,
                },
            ],
        )
        col = Collection.objects.create(
            title="Mitgliedsantrag",
            slug="mitgliedsantrag-opts",
            template=tpl,
            owner=self.staff,
            is_public=True,
            allow_public_submit=True,
        )
        res = self.client.get(reverse("site_kit:public_form", args=[col.slug]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'type="radio"')
        self.assertContains(res, "Aktives Mitglied (62 Euro)")
        self.assertContains(res, "Fördermitglied (31 Euro)")
        self.assertContains(res, "Familienmitglied (93 Euro)")
        self.assertContains(res, '<option value="Ja">Ja</option>')
        self.assertContains(res, '<option value="Nein">Nein</option>')
        self.assertContains(res, 'value="Malerei"')
        self.assertContains(res, 'value="Grafik"')
        self.assertContains(res, 'Mitgliedschaft')
        self.assertContains(res, 'col-md-6')
        self.assertContains(res, 'custom_nachname')
        self.assertContains(res, 'Aufnahme in den Mein Verein.')
        self.assertNotContains(res, '[[ORG_NAME]]')
        self.assertContains(res, 'd-print-flex')

    def test_video_block_padding_autoplay_and_filename_display(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="VideoOpts", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "video",
                "title": "Clip",
                "video_url": "https://example.com/clip.mp4",
                "video_padding": "none",
                "video_autoplay": "1",
            },
        )
        self.client.logout()
        pub = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub, "card-body p-0")
        self.assertContains(pub, "autoplay muted loop playsinline")

    def test_people_grid_ordering_options(self):
        from domain_kit.models import Person
        Person.objects.create(first_name="Zoe", last_name="Alpha", is_public=True)
        Person.objects.create(first_name="Anna", last_name="Zeta", is_public=True)
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="PeopleOrder", is_published=True)
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "add_block",
                "block_type": "people_grid",
                "title": "Team",
                "people_layout_present": "1",
                "people_layout": "carousel",
                "people_order": "first_name",
            },
        )
        self.client.logout()
        html = self.client.get(reverse("site_kit:page_detail", args=[p.slug])).content.decode()
        self.assertLess(html.index("Anna Zeta"), html.index("Zoe Alpha"))

        # Edit modal for collection_list includes unified image_shape, image_aspect, and limit fields
        self.client.force_login(self.staff)
        p_cl = PublicPage.objects.create(title="CLParity", is_published=True)
        PageBlock.objects.create(page=p_cl, block_type="collection_list", title="Listen", config_json={"collection_slug": ""})
        ed = self.client.get(reverse("site_kit:page_edit", args=[p_cl.id]))
        self.assertContains(ed, 'name="image_shape"')
        self.assertContains(ed, 'name="image_aspect"')
        self.assertContains(ed, 'name="news_layout"')
        self.assertContains(ed, 'name="limit"')

    def test_separate_locked_website_theme_independent_from_admin_app_theme(self):
        from site_kit.models import SiteConfig

        self.client.force_login(self.staff)
        # 1. Set admin app theme to #118844 and lock it for the public website
        self.client.post(reverse("design_studio:save"), {"gradient_start": "#118844", "gradient_end": "#0d6efd", "theme_mood": "modern"})
        r_lock = self.client.post(reverse("design_studio:website_theme_action"), {"website_theme_action": "lock"})
        self.assertEqual(r_lock.status_code, 302)
        sc = SiteConfig.get_solo()
        self.assertTrue(sc.website_theme_locked)

        # 2. Change admin app theme to #cc2255
        self.client.post(reverse("design_studio:save"), {"gradient_start": "#cc2255", "gradient_end": "#0d6efd", "theme_mood": "modern"})
        self.client.logout()

        # Public website still renders locked #118844, not #cc2255
        p = PublicPage.objects.create(title="ThemeLock", is_published=True)
        pub_locked = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub_locked, "--bs-primary: #118844")
        self.assertNotContains(pub_locked, "--bs-primary: #cc2255")

        # 3. Unlock -> public website follows admin app theme #cc2255 again
        self.client.force_login(self.staff)
        self.client.post(reverse("design_studio:website_theme_action"), {"website_theme_action": "unlock"})
        self.client.logout()
        pub_unlocked = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(pub_unlocked, "--bs-primary: #cc2255")

    def test_web_menu_brand_decoupling_logo_and_site_name(self):
        from site_kit.models import SiteConfig
        from site_kit.views import save_web_menu_config

        cfg = SiteConfig.get_solo()
        cfg.site_name = "Kunstverein Musterstadt"
        cfg.save()
        p = PublicPage.objects.create(title="BrandTest", is_published=True)

        # Hide site name in navbar, keep logo; <title> and footer still keep site_name
        save_web_menu_config({"show_logo": True, "show_site_name": False, "brand_title": "", "items": {}})
        res_no_name = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertNotContains(res_no_name, '<span class="brand-text">')
        self.assertContains(res_no_name, "bi-shield-check")
        self.assertContains(res_no_name, "<title>BrandTest – Kunstverein Musterstadt</title>")

        # Custom brand_title + hide logo
        save_web_menu_config({"show_logo": False, "show_site_name": True, "brand_title": "KV Kurz", "items": {}})
        res_custom = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res_custom, '<span class="brand-text">KV Kurz</span>')
        self.assertNotContains(res_custom, "bi-shield-check")

    def test_web_menu_logo_variations_and_nav_padding(self):
        from site_kit.models import SiteConfig
        from site_kit.views import save_web_menu_config

        cfg = SiteConfig.get_solo()
        cfg.logo_url = "https://example.com/logo.png"
        cfg.save()
        p = PublicPage.objects.create(title="LogoVar", is_published=True)

        save_web_menu_config({
            "show_logo": True,
            "show_site_name": False,
            "logo_size": "lg",
            "logo_shape": "square",
            "logo_bg": "light_badge",
            "nav_padding": "flush_edge",
            "items": {},
        })
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res, "site-logo-lg")
        self.assertContains(res, "rounded-0")
        self.assertContains(res, "bg-white p-1 shadow-sm")
        self.assertContains(res, "site-webnav-pad-flush_edge")
        self.assertContains(res, "ps-0 pe-3 pe-md-4")

    def test_build_program_data_year_filter_and_planning(self):
        from datetime import date, datetime as _dt
        from django.utils import timezone as _tz
        from cal_kit.models import CalendarEvent, OfferingTemplate, Program
        from site_kit.views import _build_program_data

        aware = lambda s: _tz.make_aware(_dt.strptime(s, "%Y-%m-%d %H:%M"))
        prog, _ = Program.objects.get_or_create(slug="jahresprogramm", defaults={"title": "Jahresprogramm", "is_public": True})
        cur = _tz.now().year

        def mk(title, **ev):
            tpl = OfferingTemplate.objects.create(user=self.staff, title=title, program=prog, show_in_program=True, is_active=True)
            if ev:
                CalendarEvent.objects.create(user=self.staff, offering_template=tpl, title=title, is_public=True, **ev)
            return tpl

        mk("A Einzel", start_at=aware(f"{cur}-03-07 10:00"), end_at=aware(f"{cur}-03-07 13:00"))
        mk("B Kurstage", start_at=aware(f"{cur}-03-14 10:00"), end_at=aware(f"{cur}-03-14 17:00"), recurrence_rule="custom",
           custom_dates_json=[{"date": f"{cur}-03-14", "start": "10:00", "end": "17:00"}, {"date": f"{cur}-03-15", "start": "10:00", "end": "16:00"}])
        mk("C Taeglich", start_at=aware(f"{cur}-04-10 13:00"), end_at=aware(f"{cur}-04-10 18:00"), recurrence_rule="daily", recurrence_until=date(cur, 4, 11))
        mk("D Naechstes", start_at=aware(f"{cur + 1}-01-21 10:00"), end_at=aware(f"{cur + 1}-01-21 12:00"))
        mk("E Planung")

        titles = lambda d: sorted(i["offering"].title for i in d["items"])
        d = _build_program_data(year=str(cur), program_slug="jahresprogramm")
        self.assertEqual(titles(d), ["A Einzel", "B Kurstage", "C Taeglich", "E Planung"])
        self.assertEqual(d["unscheduled_count"], 1)
        d = _build_program_data(year=str(cur + 1), program_slug="jahresprogramm")
        self.assertEqual(titles(d), ["D Naechstes", "E Planung"])
        d = _build_program_data(year=str(cur - 1), program_slug="jahresprogramm")
        self.assertEqual(titles(d), [])
        self.assertEqual(d["unscheduled_count"], 0)
        d = _build_program_data(program_slug="jahresprogramm")
        self.assertEqual(len(d["items"]), 5)

    def test_studio_smoke_switcher_accordion_picker(self):
        from cal_kit.models import Program
        Program.objects.get_or_create(slug="jahresprogramm", defaults={"title": "Jahresprogramm", "is_public": True})
        self.client.force_login(self.staff)
        r = self.client.get("/programm/studio/?jahr=2026")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/programm/jahresprogramm/studio/", r["Location"])
        r = self.client.get(r["Location"])
        self.assertEqual(r.status_code, 200)
        for needle in ("pbProgramSwitch", "pb-acc", "dsMediaPickerModal", "pbAddrMode", "pbCollapse"):
            self.assertContains(r, needle)

    def test_annual_program_block_defaults_and_options(self):
        from datetime import timedelta
        from django.utils import timezone
        from cal_kit.models import CalendarEvent, OfferingTemplate, Program

        prog, _ = Program.objects.get_or_create(slug="jahresprogramm", defaults={"title": "Jahresprogramm", "is_public": True})
        tpl = OfferingTemplate.objects.create(user=self.staff, title="Aquarellkurs Blocktest", program=prog, show_in_program=True, is_active=True)
        CalendarEvent.objects.create(
            user=self.staff,
            offering_template=tpl,
            title="Aquarellkurs Blocktest",
            start_at=timezone.now() + timedelta(days=10),
            end_at=timezone.now() + timedelta(days=10, hours=2),
            is_public=True,
            allow_registration=True,
        )

        p = PublicPage.objects.create(title="StartProgTest", is_published=True)
        blk = PageBlock.objects.create(page=p, block_type="annual_program", title="Unser Programm", config_json={})

        # Without program_slug it should automatically fall back to jahresprogramm and show offerings
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res, "Aquarellkurs Blocktest")

        # Edit modal exposes program_slug, program_layout, limit, show_filters, show_pdf_button
        self.client.force_login(self.staff)
        ed = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertContains(ed, 'name="program_slug"')
        self.assertContains(ed, 'name="program_layout"')
        self.assertContains(ed, 'name="show_filters"')

        # Save compact layout + limit=1
        self.client.post(
            reverse("site_kit:page_edit", args=[p.id]),
            {
                "action": "edit_block",
                "block_id": blk.id,
                "title": "Kompakt-Programm",
                "program_layout_present": "1",
                "program_slug": "__all__",
                "program_layout": "compact",
                "limit": "1",
                "show_pdf_button": "on",
            },
        )
        self.client.logout()
        res2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res2, "Aquarellkurs Blocktest")
        self.assertContains(res2, "Alle Angebote ansehen")

    def test_collection_list_block_sort_and_category_filter(self):
        from domain_kit.models import Category
        from list_kit.models import Collection, Entry, ListTemplate

        cat1 = Category.objects.create(name="Malerei", code="MAL", purpose="list")
        cat2 = Category.objects.create(name="Plastik", code="PLA", purpose="list")
        tpl = ListTemplate.objects.create(name="ThemenSort", slug="themen-sort", content_type="list", use_category=True, use_position=True)
        col = Collection.objects.create(title="ThemenSortCol", slug="themen-sort-col", template=tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=col, title="Zebra", visibility="public", category_id=cat1.id, category_label=cat1.name, position=10)
        Entry.objects.create(collection=col, title="Ahorn", visibility="public", category_id=cat1.id, category_label=cat1.name, position=20)
        Entry.objects.create(collection=col, title="Beton", visibility="public", category_id=cat2.id, category_label=cat2.name, position=30)

        p = PublicPage.objects.create(title="ColSortPage", is_published=True)
        PageBlock.objects.create(
            page=p,
            block_type="collection_list",
            title="Sortiert",
            config_json={"collection_slug": col.slug, "collection_sort": "title", "collection_category": str(cat1.id)},
        )
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        html = res.content.decode()
        self.assertIn("Ahorn", html)
        self.assertIn("Zebra", html)
        self.assertNotIn("Beton", html)
        self.assertLess(html.index("Ahorn"), html.index("Zebra"))

    def test_block_image_position_size_and_text_wrap(self):
        from list_kit.models import Collection, Entry, ListTemplate

        tpl = ListTemplate.objects.create(name="WrapTest", slug="wrap-test", content_type="list")
        col = Collection.objects.create(title="WrapCol", slug="wrap-col", template=tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=col, title="Wrapped", image_url="https://example.com/a.jpg", visibility="public")

        p = PublicPage.objects.create(title="WrapPage", is_published=True)
        PageBlock.objects.create(
            page=p,
            block_type="collection_list",
            config_json={"collection_slug": col.slug, "image_position": "top-right", "image_size": "lg", "image_wrap": True},
        )
        PageBlock.objects.create(
            page=p,
            block_type="text_image",
            title="TextWrap",
            body="Langer Text",
            image_url="https://example.com/b.jpg",
            config_json={"image_position": "middle-left", "image_size": "sm", "image_wrap": True},
        )
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res, "float-end ms-3")
        self.assertContains(res, "float-md-start me-md-4")
        self.assertContains(res, "max-width:140px;")
        self.assertContains(res, "border-top mt-auto")

    def test_collection_list_show_entry_person_filters_by_is_public(self):
        from domain_kit.models import Person
        from list_kit.models import Collection, Entry, ListTemplate

        p_pub = Person.objects.create(first_name="Clara", last_name="Public", is_public=True)
        p_priv = Person.objects.create(first_name="Max", last_name="Privat", is_public=False)
        tpl = ListTemplate.objects.create(name="PersList", slug="pers-list", content_type="list", use_person=True)
        col = Collection.objects.create(title="PersCol", slug="pers-col", template=tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=col, title="Öffentlich", visibility="public", person_id=p_pub.id, person_label=p_pub.full_name)
        Entry.objects.create(collection=col, title="Intern", visibility="public", person_id=p_priv.id, person_label=p_priv.full_name)

        p = PublicPage.objects.create(title="PersPage", is_published=True)
        PageBlock.objects.create(
            page=p,
            block_type="collection_list",
            config_json={"collection_slug": col.slug, "show_entry_person": True},
        )
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res, "Clara Public", count=1)
        self.assertNotContains(res, "Max Privat")

    def test_wired_block_fields_intro_full_footer_bg_color_cta_rich_html_and_news_teaser(self):
        from list_kit.models import Collection, Entry
        from list_kit.services import seed_default_templates

        seed_default_templates()
        news_tpl = next(t for t in seed_default_templates() if t.slug == "news-aktuelles")
        col = Collection.objects.create(title="Aktuelles", slug="news", template=news_tpl, owner=self.staff, is_public=True)
        ne = Entry.objects.create(
            collection=col,
            title="Teaser-Meldung",
            subtitle="Kompakter Untertitel für die Karte",
            notes="Ausführlicher Artikeltext.",
            visibility="public",
        )

        p = PublicPage.objects.create(title="WiredTest", is_published=True)
        b_news = PageBlock.objects.create(
            page=p,
            block_type="news_feed",
            title="Alle News",
            subtitle="Redaktionelles Untertitle-Feld",
            body="Einleitungstext über dem Feed",
            config_json={"style_variant": "card", "bg_color": "#eef5ff", "full_footer": False},
        )
        b_rich = PageBlock.objects.create(
            page=p,
            block_type="rich_html",
            title="Freier Block",
            body="<p>HTML-Inhalt</p>",
            image_url="https://example.com/hero.jpg",
            config_json={"image_position": "middle-left", "image_size": "lg"},
        )
        b_hero = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="HeroTitel",
            cta_label="Zur Anmeldung",
            cta_url="/termine/",
            image_url="https://example.com/h.jpg",
            config_json={"image_size": "sm"},
        )

        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res, "Redaktionelles Untertitle-Feld")
        self.assertContains(res, "Einleitungstext über dem Feed")
        self.assertContains(res, "Kompakter Untertitel für die Karte")
        self.assertContains(res, "background: #eef5ff !important;")
        # full_footer=False renders inline footer inside card-body instead of border-top mt-auto
        self.assertContains(res, "pt-2 mt-2 border-top")
        self.assertNotContains(res, "border-top mt-auto")
        # rich_html supports middle-left & image_size=lg; hero supports image_size=sm
        self.assertContains(res, "flex-md-row-reverse")
        self.assertContains(res, "max-width:340px;")
        self.assertContains(res, "max-width:140px;")

        # Editor form preserves cta_label/cta_url and omits Block-Bild for news_feed
        self.client.force_login(self.staff)
        ed = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertContains(ed, 'name="cta_label"')
        self.assertContains(ed, "Zur Anmeldung")

        # News detail & Quick News subtitle
        det = self.client.get(reverse("site_kit:news_detail", args=[ne.slug]))
        self.assertContains(det, "Kompakter Untertitel für die Karte")

        # Turn full_footer back ON (default) and verify full-width bar renders
        b_news.config_json["full_footer"] = True
        b_news.save()
        res2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res2, "border-top mt-auto")

    def test_collection_entry_detail_renders_cover_media_asset_and_gallery_media_asset(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from design_studio.models import MediaAsset
        from list_kit.models import Collection, Entry, EntryImage, ListTemplate

        tpl = ListTemplate.objects.create(
            name="KosmosSiteTpl",
            slug="kosmos-site-tpl",
            use_cover_image=True,
            use_subtitle=True,
            use_image=True,
        )
        col = Collection.objects.create(title="Kosmos", slug="kosmos-site-col", template=tpl, owner=self.staff, is_public=True)
        cov_asset = MediaAsset.objects.create(
            title="Kosmos Cover",
            file=SimpleUploadedFile("kosmos_cov.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, content_type="image/png"),
        )
        extra_asset = MediaAsset.objects.create(
            title="Kosmos Extra",
            file=SimpleUploadedFile("kosmos_extra.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, content_type="image/png"),
        )
        entry = Entry.objects.create(
            collection=col,
            title="Moodstickzz",
            subtitle="Wellbeing & Sensorik",
            notes="Verbinde Düfte mit Musik.",
            cover_media_asset=cov_asset,
            visibility="public",
        )
        EntryImage.objects.create(entry=entry, media_asset=extra_asset, caption="Detailfoto")

        res = self.client.get(reverse("site_kit:collection_entry_detail", args=[entry.pk]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, cov_asset.url)
        self.assertContains(res, extra_asset.url)
        # Default: no created_at date shown when template has no date field and show_date is False
        today_str = entry.created_at.strftime("%d.%m.%Y")
        self.assertNotContains(res, today_str)

        # Public collection_list block also hides date and collection title by default
        p = PublicPage.objects.create(title="KosmosPage", is_published=True)
        col_blk = PageBlock.objects.create(
            page=p,
            block_type="collection_list",
            title="",
            config_json={"collection_slug": col.slug},
        )
        res_blk = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertEqual(res_blk.status_code, 200)
        self.assertContains(res_blk, cov_asset.url)
        self.assertNotContains(res_blk, today_str)
        self.assertNotContains(res_blk, "<span>Kosmos</span>")

        # show_collection_title=True displays collection title when block.title is empty
        col_blk.config_json["show_collection_title"] = True
        col_blk.save()
        res_col_t = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res_col_t, "<span>Kosmos</span>")

        # Explicit block.title overrides collection title
        col_blk.title = "Unser Kosmos"
        col_blk.config_json["show_collection_title"] = False
        col_blk.save()
        res_cust_t = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res_cust_t, "<span>Unser Kosmos</span>")

        # Enabling show_date on template displays the date in both block and detail
        tpl.ui_style_json = {"show_date": True}
        tpl.save()
        res_det2 = self.client.get(reverse("site_kit:collection_entry_detail", args=[entry.pk]))
        self.assertContains(res_det2, today_str)
        res_blk2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertContains(res_blk2, today_str)

        # News list renders cover_media_asset
        news_tpl = ListTemplate.objects.create(name="NewsMediaTpl", slug="news-media-tpl", content_type="news", use_cover_image=True)
        news_col = Collection.objects.create(title="NewsMedia", slug="news-media-col", template=news_tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=news_col, title="Media News", cover_media_asset=cov_asset, visibility="public")
        res_news = self.client.get(reverse("site_kit:news_list"))
        self.assertEqual(res_news.status_code, 200)
        self.assertContains(res_news, cov_asset.url)

    def test_block_image_size_xs_to_full_applies_to_hero_text_image_and_feeds(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from design_studio.models import MediaAsset
        from list_kit.models import Collection, Entry, ListTemplate

        asset = MediaAsset.objects.create(
            title="Size Asset",
            file=SimpleUploadedFile("size_asset.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, content_type="image/png"),
        )
        tpl = ListTemplate.objects.create(name="SizeTpl", slug="size-tpl", use_cover_image=True)
        col = Collection.objects.create(title="SizeCol", slug="size-col", template=tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=col, title="SizeItem", cover_media_asset=asset, visibility="public")

        p = PublicPage.objects.create(title="SizePage", is_published=True)
        PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="HeroXS",
            media_asset=asset,
            config_json={"image_size": "xs", "image_position": "middle-right", "image_aspect": "square"},
        )
        PageBlock.objects.create(
            page=p,
            block_type="text_image",
            title="TextXL",
            body="Text",
            media_asset=asset,
            config_json={"image_size": "xl", "image_position": "middle-left"},
        )
        PageBlock.objects.create(
            page=p,
            block_type="collection_list",
            config_json={"collection_slug": col.slug, "image_size": "xs", "image_position": "middle-right"},
        )
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "max-width:72px;")
        self.assertContains(res, "max-width:460px;")
        self.assertContains(res, "width: 56px;")

    def test_dynamic_list_kit_fields_across_faq_and_collection_blocks(self):
        from list_kit.models import Collection, Entry, ListTemplate

        faq_tpl = ListTemplate.objects.create(
            name="FAQ Dyn",
            slug="faq-dyn",
            content_type="faq",
            use_url=True,
            use_subtitle=True,
            use_location=True,
            custom_fields_json=[
                {"key": "handbuch_url", "label": "Handbuch-Link", "type": "url", "show_on_card": True},
                {"key": "kontakt_mail", "label": "Rückfragen", "type": "email", "show_on_card": True},
            ],
        )
        faq_col = Collection.objects.create(title="FAQ Dyn Col", slug="faq-dyn-col", template=faq_tpl, owner=self.staff, is_public=True)
        faq_entry = Entry.objects.create(
            collection=faq_col,
            title="Wo finde ich die Satzung?",
            subtitle="Vereinsdokumente",
            notes="Alle Unterlagen stehen online bereit.",
            url="https://example.org/satzung",
            url_label="Zur Satzung",
            location="Vereinsheim",
            custom_data_json={
                "handbuch_url": "https://example.org/handbuch",
                "kontakt_mail": "info@example.org",
            },
            visibility="public",
        )
        # Malicious javascript: URL must be blocked
        Entry.objects.create(
            collection=faq_col,
            title="XSS Frage",
            notes="Sicher.",
            url="javascript:alert(1)",
            url_label="Böse",
            visibility="public",
        )

        list_tpl = ListTemplate.objects.create(
            name="Projekte Dyn",
            slug="projekte-dyn",
            content_type="list",
            use_url=True,
            use_location=True,
            use_category=True,
            custom_fields_json=[
                {"key": "projekt_link", "label": "Projektseite", "type": "url", "show_on_card": True},
            ],
        )
        list_col = Collection.objects.create(title="Projekte", slug="projekte-dyn-col", template=list_tpl, owner=self.staff, is_public=True)
        list_entry = Entry.objects.create(
            collection=list_col,
            title="Ausstellung Sommer",
            notes="Kurze Beschreibung",
            url="/termine/",
            url_label="Zum Termin",
            location="Kapelle Aspach",
            category_label="Programm",
            custom_data_json={"projekt_link": "https://example.org/sommer"},
            visibility="public",
        )

        news_tpl = ListTemplate.objects.create(
            name="News Dyn",
            slug="news-dyn",
            content_type="news",
            use_url=True,
            use_location=True,
            use_category=True,
            custom_fields_json=[
                {"key": "news_link", "label": "Programm-Link", "type": "url", "show_on_card": True},
            ],
        )
        news_col = Collection.objects.create(title="News Dyn Col", slug="news-dyn-col", template=news_tpl, owner=self.staff, is_public=True)
        news_entry = Entry.objects.create(
            collection=news_col,
            title="Jahresprogramm 2027",
            notes="Endlich da!",
            url="https://example.org/programm-2027",
            url_label="zum Programm",
            location="Alte Kapelle",
            category_label="Jahresprogramm",
            custom_data_json={"news_link": "https://example.org/extra-info"},
            visibility="public",
        )

        p = PublicPage.objects.create(title="DynFieldsPage", is_published=True)
        faq_blk = PageBlock.objects.create(
            page=p,
            block_type="faq_list",
            title="Häufige Fragen",
            config_json={"collection_slug": faq_col.slug, "limit": 10},
        )
        col_blk = PageBlock.objects.create(
            page=p,
            block_type="collection_list",
            title="Projekte",
            config_json={"collection_slug": list_col.slug, "limit": 10},
        )
        news_blk = PageBlock.objects.create(
            page=p,
            block_type="news_feed",
            title="Aktuelles",
            config_json={"collection_slug": news_col.slug, "limit": 10},
        )

        # 1. FAQ (no detail view): all active fields appear automatically; collection_list & news_feed stay clean by default!
        res = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode("utf-8")
        self.assertIn("https://example.org/satzung", html)
        self.assertIn("Zur Satzung", html)
        self.assertIn("https://example.org/handbuch", html)
        self.assertIn("Handbuch-Link", html)
        self.assertIn("mailto:info@example.org", html)
        self.assertIn("Vereinsheim", html)
        self.assertIn("Vereinsdokumente", html)
        self.assertIn("btn-outline-primary rounded-pill", html)
        self.assertNotIn("javascript:alert(1)", html)
        # Teaser cards of collection_list & news_feed must NOT show extra badges/links by default
        self.assertNotIn("Zum Termin", html)
        self.assertNotIn("https://example.org/sommer", html)
        self.assertNotIn("Kapelle Aspach", html)
        self.assertNotIn("zum Programm", html)
        self.assertNotIn("Alte Kapelle", html)
        self.assertNotIn("https://example.org/extra-info", html)

        # 2. Detail pages automatically render all meta & custom fields
        list_det = self.client.get(reverse("site_kit:collection_entry_detail", args=[list_entry.id]))
        self.assertEqual(list_det.status_code, 200)
        list_det_html = list_det.content.decode("utf-8")
        self.assertIn("Kapelle Aspach", list_det_html)
        self.assertIn("Programm", list_det_html)
        self.assertIn("Zum Termin", list_det_html)
        self.assertIn('href="https://example.org/sommer"', list_det_html)

        news_det = self.client.get(reverse("site_kit:news_detail", args=[news_entry.slug]))
        self.assertEqual(news_det.status_code, 200)
        news_det_html = news_det.content.decode("utf-8")
        self.assertIn("Alte Kapelle", news_det_html)
        self.assertIn("Jahresprogramm", news_det_html)
        self.assertIn("zum Programm", news_det_html)
        self.assertIn('href="https://example.org/extra-info"', news_det_html)

        # 3. Page editor exposes collection_fields_json & dynamic field UI
        self.client.force_login(self.staff)
        ed_res = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertEqual(ed_res.status_code, 200)
        ed_html = ed_res.content.decode("utf-8")
        self.assertIn("data-dyn-fields-box", ed_html)
        self.assertIn("cf:handbuch_url", ed_html)
        self.assertIn("field_link_style", ed_html)
        self.assertIn("dynamic_fields_mode", ed_html)

        # 4. Opt-In on collection_list & news_feed via edit_block: toggle ON then OFF again
        self.client.post(reverse("site_kit:page_edit", args=[p.id]), {
            "action": "edit_block",
            "block_id": col_blk.id,
            "title": "Projekte",
            "collection_slug": list_col.slug,
            "limit": "10",
            "dynamic_fields_present": "1",
            "dynamic_fields_mode": "opt_in",
            "available_field_keys": ["url", "location", "category", "cf:projekt_link"],
            "visible_fields": ["location", "cf:projekt_link"],
        })
        col_blk.refresh_from_db()
        self.assertEqual(col_blk.config_json.get("shown_fields"), ["location", "cf:projekt_link"])
        res_opt_in = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        html_opt_in = res_opt_in.content.decode("utf-8")
        self.assertIn("Kapelle Aspach", html_opt_in)
        self.assertIn("https://example.org/sommer", html_opt_in)
        self.assertNotIn("Zum Termin", html_opt_in)

        # Turn all extra fields OFF again
        self.client.post(reverse("site_kit:page_edit", args=[p.id]), {
            "action": "edit_block",
            "block_id": col_blk.id,
            "title": "Projekte",
            "collection_slug": list_col.slug,
            "limit": "10",
            "dynamic_fields_present": "1",
            "dynamic_fields_mode": "opt_in",
            "available_field_keys": ["url", "location", "category", "cf:projekt_link"],
        })
        col_blk.refresh_from_db()
        self.assertEqual(col_blk.config_json.get("shown_fields"), [])
        res_opt_off = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertNotIn("Kapelle Aspach", res_opt_off.content.decode("utf-8"))

        # 5. Opt-Out via edit_block on faq_list: hide location, switch link style to classic text link
        self.client.post(reverse("site_kit:page_edit", args=[p.id]), {
            "action": "edit_block",
            "block_id": faq_blk.id,
            "title": "Häufige Fragen",
            "collection_slug": faq_col.slug,
            "limit": "10",
            "field_link_style": "link",
            "dynamic_fields_present": "1",
            "dynamic_fields_mode": "opt_out",
            "available_field_keys": ["subtitle", "url", "location", "cf:handbuch_url", "cf:kontakt_mail"],
            "visible_fields": ["subtitle", "url", "cf:handbuch_url", "cf:kontakt_mail"],
        })
        faq_blk.refresh_from_db()
        self.assertEqual(faq_blk.config_json.get("hidden_fields"), ["location"])
        self.assertEqual(faq_blk.config_json.get("field_link_style"), "link")

        # 6. Adding a brand-new field to FAQ ListTemplate makes it appear IMMEDIATELY without re-saving block!
        faq_tpl.custom_fields_json = list(faq_tpl.custom_fields_json) + [
            {"key": "neu_hinweis", "label": "Neuer Hinweis", "type": "text", "show_on_card": True},
        ]
        faq_tpl.save(update_fields=["custom_fields_json"])
        faq_entry.custom_data_json = {**faq_entry.custom_data_json, "neu_hinweis": "Sofort sichtbar!"}
        faq_entry.save(update_fields=["custom_data_json"])

        res2 = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        html2 = res2.content.decode("utf-8")
        self.assertNotIn("Vereinsheim", html2)
        self.assertIn("Neuer Hinweis", html2)
        self.assertIn("Sofort sichtbar!", html2)
        self.assertIn("https://example.org/satzung", html2)

        # 7. Entry detail page renders custom url & email as clickable links
        det_res = self.client.get(reverse("site_kit:collection_entry_detail", args=[faq_entry.id]))
        self.assertEqual(det_res.status_code, 200)
        det_html = det_res.content.decode("utf-8")
        self.assertIn('href="https://example.org/handbuch"', det_html)
        self.assertIn('href="mailto:info@example.org"', det_html)

        # 8. FAQ block links directly to FAQ detail view
        self.assertIn(reverse("site_kit:collection_entry_detail", args=[faq_entry.id]), html2)

        # 9. Single Source of Truth: changing template field_visibility drives news_feed block, /news/, and news_detail
        news_tpl.ui_style_json = {
            **(news_tpl.ui_style_json or {}),
            "field_visibility": {
                "location": {"internal": True, "block": True, "detail": True},
                "category": {"internal": True, "block": False, "detail": False},
                "url": {"internal": True, "block": False, "detail": False},
                "cf:news_link": {"internal": True, "block": False, "detail": False},
            },
        }
        news_tpl.save(update_fields=["ui_style_json"])

        res_tpl_blk = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertIn("Alte Kapelle", res_tpl_blk.content.decode("utf-8"))
        self.assertNotIn("zum Programm", res_tpl_blk.content.decode("utf-8"))

        res_news_list = self.client.get(reverse("site_kit:news_list"))
        self.assertIn("Alte Kapelle", res_news_list.content.decode("utf-8"))

        res_news_det2 = self.client.get(reverse("site_kit:news_detail", args=[news_entry.slug]))
        det2_html = res_news_det2.content.decode("utf-8")
        article_html = det2_html.split("<article", 1)[1].split("</article>", 1)[0]
        self.assertIn("Alte Kapelle", article_html)
        self.assertNotIn("Jahresprogramm", article_html.replace("Jahresprogramm 2027", ""))
        self.assertNotIn("zum Programm", article_html)
        self.assertNotIn("https://example.org/extra-info", article_html)

        # 10. Clearing block override via edit_block returns block to template defaults
        self.client.post(reverse("site_kit:page_edit", args=[p.id]), {
            "action": "edit_block",
            "block_id": col_blk.id,
            "title": "Projekte",
            "collection_slug": list_col.slug,
            "limit": "10",
            "dynamic_fields_present": "1",
            "override_template_fields_present": "1",
        })
        col_blk.refresh_from_db()
        self.assertFalse(col_blk.config_json.get("override_template_fields"))
        self.assertNotIn("shown_fields", col_blk.config_json)

    def test_custom_link_labels_and_page_link_second_button_in_card_and_detail(self):
        from list_kit.models import Collection, Entry, ListTemplate

        tpl = ListTemplate.objects.create(
            name="Kosmos Showcase",
            slug="kosmos-showcase",
            content_type="list",
            use_url=True,
            use_subtitle=True,
            custom_fields_json=[
                {"key": "demo_link", "label": "Demo starten", "type": "page_link", "show_on_card": True},
            ],
            ui_style_json={
                "default_url_label": "Ansehen",
                "field_visibility": {
                    "url": {"internal": True, "block": True, "detail": True},
                    "cf:demo_link": {"internal": True, "block": True, "detail": True},
                },
            },
        )
        col = Collection.objects.create(title="Kosmos", slug="kosmos-show", template=tpl, owner=self.staff, is_public=True)
        entry = Entry.objects.create(
            collection=col,
            title="Moodstickzz",
            subtitle="Wellbeing & Sensorik",
            notes="NFC-Duftsticks",
            url="https://example.org/moodstickzz",
            custom_data_json={"demo_link": "https://example.org/demo"},
            visibility="public",
        )
        page = PublicPage.objects.create(title="Kosmos", slug="kosmos-page", is_published=True)
        PageBlock.objects.create(
            page=page,
            block_type="collection_list",
            title="Kosmos",
            config_json={
                "collection_slug": col.slug,
                "detail_link_label": "Details",
                "default_url_label": "Projekt ansehen",
                "field_link_style": "link",
            },
            position=1,
        )

        # Public block page: custom detail label, block default_url_label fallback, and page_link rendered as link
        res_page = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(res_page.status_code, 200)
        html_page = res_page.content.decode("utf-8")
        self.assertIn("Projekt ansehen", html_page)
        self.assertIn("Demo starten", html_page)
        self.assertIn('href="https://example.org/demo"', html_page)
        self.assertIn("Details &rarr;", html_page)

        # Detail view: primary button uses template default_url_label ("Ansehen") + second action button for page_link
        res_det = self.client.get(reverse("site_kit:collection_entry_detail", args=[entry.id]))
        self.assertEqual(res_det.status_code, 200)
        html_det = res_det.content.decode("utf-8")
        self.assertIn("Ansehen", html_det)
        self.assertIn("Demo starten", html_det)
        self.assertIn('href="https://example.org/demo"', html_det)
        self.assertNotIn("Mehr erfahren", html_det)

    def test_downloads_block_config_public_doc_preview_and_wysiwyg_link(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from domain_kit.models import Category, Document

        cat_form = Category.objects.create(name="Formulare", purpose="document")
        cat_other = Category.objects.create(name="Sonstiges", purpose="document")
        pub_doc = Document.objects.create(
            title="Vereinssatzung",
            category=cat_form,
            topic="general",
            is_public=True,
            file=SimpleUploadedFile("satzung.txt", b"Paragraph 1: Name des Vereins.", content_type="text/plain"),
            file_name="satzung.txt",
        )
        other_doc = Document.objects.create(
            title="Flyer Sommer",
            category=cat_other,
            topic="general",
            is_public=True,
            file=SimpleUploadedFile("flyer.txt", b"Sommerfest", content_type="text/plain"),
            file_name="flyer.txt",
        )
        priv_doc = Document.objects.create(
            title="Internes Protokoll",
            category=cat_form,
            topic="general",
            is_public=False,
            file=SimpleUploadedFile("intern.txt", b"Vertraulich", content_type="text/plain"),
            file_name="intern.txt",
        )

        # 1. Public document endpoints: 200 for public, 404 for private (anonymous)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("site_kit:public_doc_view", args=[pub_doc.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("site_kit:public_doc_download", args=[pub_doc.id])).status_code, 200)
        r_prev = self.client.get(reverse("site_kit:public_doc_preview", args=[pub_doc.id]))
        self.assertEqual(r_prev.status_code, 200)
        self.assertEqual(r_prev.json()["title"], "Vereinssatzung")
        self.assertEqual(self.client.get(reverse("site_kit:public_doc_view", args=[priv_doc.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("site_kit:public_doc_preview", args=[priv_doc.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("site_kit:public_doc_download", args=[priv_doc.id])).status_code, 404)

        # 2. Downloads block with category filter + cards layout + WYSIWYG block with doc preview link
        page = PublicPage.objects.create(title="Downloads Test", slug="downloads-test", is_published=True)
        PageBlock.objects.create(
            page=page,
            block_type="downloads",
            title="Formulare",
            config_json={
                "doc_category": str(cat_form.id),
                "doc_layout": "cards",
                "doc_show_preview": True,
            },
            position=1,
        )
        PageBlock.objects.create(
            page=page,
            block_type="rich_html",
            title="Hinweis",
            body=f'<p>Lies unsere <a href="/dokument/{pub_doc.id}/ansehen/" class="site-doc-link">Satzung</a>.</p>',
            position=2,
        )
        res = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(res.status_code, 200)
        html_out = res.content.decode("utf-8")
        self.assertIn("Vereinssatzung", html_out)
        self.assertNotIn("Flyer Sommer", html_out)
        self.assertNotIn("Internes Protokoll", html_out)
        self.assertIn("site-doc-preview-btn", html_out)
        self.assertIn(f'href="/dokument/{pub_doc.id}/ansehen/"', html_out)
        self.assertIn('id="siteDocPreviewModal"', html_out)

    def test_public_markdown_document_preview_reader_and_download(self):
        import json
        from django.core.files.uploadedfile import SimpleUploadedFile
        from domain_kit.models import Document

        md_bytes = (
            "# Vereinsordnung\n\n"
            "Dies ist ein **wichtiges** Dokument.\n\n"
            "| Punkt | Info |\n"
            "| --- | --- |\n"
            "| Start | 2026 |\n"
        ).encode("utf-8")
        pub_md = Document.objects.create(
            title="Vereinsordnung",
            topic="general",
            is_public=True,
            file=SimpleUploadedFile("ordnung.md", md_bytes, content_type="text/markdown"),
            file_name="ordnung.md",
        )
        priv_md = Document.objects.create(
            title="Interne Notizen",
            topic="general",
            is_public=False,
            file=SimpleUploadedFile("intern.md", b"# Geheim", content_type="text/markdown"),
            file_name="intern.md",
        )

        self.client.logout()
        r_prev = self.client.get(reverse("site_kit:public_doc_preview", args=[pub_md.id]))
        self.assertEqual(r_prev.status_code, 200)
        payload = r_prev.json()
        self.assertEqual(payload["ext"], ".md")
        self.assertIn('<article class="ds-md-preview text-start">', payload["html"])
        self.assertIn("<h1>Vereinsordnung</h1>", payload["html"])
        self.assertIn("<strong>wichtiges</strong>", payload["html"])
        self.assertIn("<table ", payload["html"])

        r_view = self.client.get(reverse("site_kit:public_doc_view", args=[pub_md.id]))
        self.assertEqual(r_view.status_code, 200)
        self.assertIn("text/html", r_view["Content-Type"])
        view_html = r_view.content.decode("utf-8")
        self.assertIn("<h1>Vereinsordnung</h1>", view_html)
        self.assertIn("Herunterladen", view_html)

        r_dl = self.client.get(reverse("site_kit:public_doc_download", args=[pub_md.id]))
        self.assertEqual(r_dl.status_code, 200)
        self.assertIn("attachment", r_dl["Content-Disposition"])
        r_dl.close()

        self.assertEqual(self.client.get(reverse("site_kit:public_doc_view", args=[priv_md.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("site_kit:public_doc_preview", args=[priv_md.id])).status_code, 404)

        # Anonymous user cannot edit
        self.assertFalse(payload["can_edit"])
        self.assertNotIn("siteDocReaderEditBtn", view_html)
        r_anon_edit = self.client.post(
            reverse("site_kit:public_doc_edit", args=[pub_md.id]),
            data=json.dumps({"action": "save", "content": "# Hack"}),
            content_type="application/json",
        )
        self.assertEqual(r_anon_edit.status_code, 403)

        # Staff user can edit, creates automatic backup, restores & purges
        self.client.force_login(self.staff)
        r_prev_adm = self.client.get(reverse("site_kit:public_doc_preview", args=[pub_md.id]))
        self.assertTrue(r_prev_adm.json()["can_edit"])
        self.assertIn("Vereinsordnung", r_prev_adm.json()["raw_content"])

        r_save = self.client.post(
            reverse("site_kit:public_doc_edit", args=[pub_md.id]),
            data=json.dumps({"action": "save", "content": "# Vereinsordnung 2027\n\nNeu!"}),
            content_type="application/json",
        )
        self.assertEqual(r_save.status_code, 200)
        d_save = r_save.json()
        self.assertIn("<h1>Vereinsordnung 2027</h1>", d_save["html"])
        self.assertEqual(len(d_save["backups"]), 1)

        r_view_after = self.client.get(reverse("site_kit:public_doc_view", args=[pub_md.id]))
        self.assertContains(r_view_after, "<h1>Vereinsordnung 2027</h1>")
        self.assertContains(r_view_after, "siteDocReaderEditBtn")

        r_purge = self.client.post(
            reverse("site_kit:public_doc_edit", args=[pub_md.id]),
            data=json.dumps({"action": "purge_backups"}),
            content_type="application/json",
        )
        self.assertEqual(r_purge.status_code, 200)
        self.assertEqual(r_purge.json()["backups"], [])

    def test_markdown_and_wysiwyg_custom_fields_render_html_in_blocks_and_detail(self):
        from list_kit.models import Collection, Entry, ListTemplate

        faq_tpl = ListTemplate.objects.create(
            name="FAQ Rich CF",
            slug="faq-rich-cf",
            content_type="faq",
            custom_fields_json=[
                {"key": "kurzantwort", "label": "Kurzantwort:", "type": "markdown", "show_on_card": True},
                {"key": "hinweis_html", "label": "Hinweis", "type": "wysiwyg", "show_on_card": True},
            ],
        )
        faq_col = Collection.objects.create(title="FAQ Rich", slug="faq-rich", template=faq_tpl, owner=self.staff, is_public=True)
        entry = Entry.objects.create(
            collection=faq_col,
            title="Anfahrt",
            custom_data_json={
                "kurzantwort": "### Kontakt\n\n**Kunstverein Aspach e.V.** Kapellenweg 5",
                "hinweis_html": '<p>Bitte <strong>Parkplatz</strong> nutzen.</p><script>alert(1)</script>',
            },
            visibility="public",
        )
        page = PublicPage.objects.create(title="FAQ Page", slug="faq-rich-page", is_published=True)
        PageBlock.objects.create(page=page, block_type="faq_list", title="FAQ", config_json={"collection_slug": faq_col.slug}, position=1)

        res_blk = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(res_blk.status_code, 200)
        html_blk = res_blk.content.decode("utf-8")
        self.assertIn("<strong>Kunstverein Aspach e.V.</strong>", html_blk)
        self.assertNotIn("### Kontakt", html_blk)
        self.assertNotIn("Kurzantwort::", html_blk)
        self.assertIn("<strong>Parkplatz</strong>", html_blk)
        self.assertNotIn("<script>alert(1)</script>", html_blk)

        res_det = self.client.get(reverse("site_kit:collection_entry_detail", args=[entry.id]))
        self.assertEqual(res_det.status_code, 200)
        html_det = res_det.content.decode("utf-8")
        self.assertIn("<strong>Kunstverein Aspach e.V.</strong>", html_det)
        self.assertIn("<strong>Parkplatz</strong>", html_det)
        self.assertNotIn("<script>alert(1)</script>", html_det)

    def test_faq_sort_order_and_all_closed_accordion_state(self):
        from list_kit.models import Collection, Entry, ListTemplate

        faq_tpl = ListTemplate.objects.create(name="FAQ Sort", slug="faq-sort", content_type="faq", use_position=True)
        faq_col = Collection.objects.create(title="FAQ Sort", slug="faq-sort-col", template=faq_tpl, owner=self.staff, is_public=True)
        Entry.objects.create(collection=faq_col, title="Zweite Frage", position=2, visibility="public")
        Entry.objects.create(collection=faq_col, title="Erste Frage", position=1, visibility="public")

        page = PublicPage.objects.create(title="FAQ Sort Page", slug="faq-sort-page", is_published=True)
        blk = PageBlock.objects.create(
            page=page,
            block_type="faq_list",
            title="FAQ",
            config_json={"collection_slug": faq_col.slug, "faq_sort": "position", "faq_initial_state": "all_closed"},
            position=1,
        )

        res_closed = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(res_closed.status_code, 200)
        html_closed = res_closed.content.decode("utf-8")
        self.assertLess(html_closed.index("Erste Frage"), html_closed.index("Zweite Frage"))
        self.assertNotIn("accordion-collapse collapse show", html_closed)

        # Switch to title sort and first_open
        blk.config_json = {"collection_slug": faq_col.slug, "faq_sort": "title", "faq_initial_state": "first_open"}
        blk.save()
        res_open = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(res_open.status_code, 200)
        html_open = res_open.content.decode("utf-8")
        self.assertIn("accordion-collapse collapse show", html_open)

    def test_news_detail_renders_cover_image_and_documents(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from domain_kit.models import Document
        from list_kit.models import Collection, Entry, EntryDocument, ListTemplate

        tpl = ListTemplate.objects.create(
            name="News Test",
            slug="news-cover-doc-test",
            content_type="news",
            use_cover_image=False,  # legacy template: cover must still render if set
            use_document=True,
            ui_style_json={"cover_image": {"position": "middle-right", "shape": "rounded", "size": "md"}},
        )
        col = Collection.objects.create(title="News", slug="news-cover-doc-col", template=tpl, owner=self.staff, is_public=True)
        doc_file = SimpleUploadedFile("programm.pdf", b"%PDF-1.4\n%%EOF\n", content_type="application/pdf")
        dom_doc = Document.objects.create(title="News-Pressemappe", topic="news", file=doc_file, is_public=True)
        tiny_png = SimpleUploadedFile("cover.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82", content_type="image/png")
        entry = Entry.objects.create(
            collection=col,
            title="Ausstellungseroeffnung",
            slug="ausstellungseroeffnung-test",
            notes="Willkommen zur Vernissage.",
            cover_image=tiny_png,
            linked_document_id=dom_doc.id,
            visibility="public",
        )
        EntryDocument.objects.create(
            entry=entry,
            title="Direkt-Flyer",
            file=SimpleUploadedFile("direkt.pdf", b"%PDF-1.4\n%%EOF\n", content_type="application/pdf"),
            is_public=True,
        )
        res = self.client.get(reverse("site_kit:news_detail", args=[entry.slug]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, entry.cover_image.url)
        self.assertContains(res, "flex-md-row-reverse")
        self.assertContains(res, "News-Pressemappe")
        self.assertContains(res, "Direkt-Flyer")
        self.assertContains(res, "site-doc-preview-btn")
        self.assertContains(res, "modal-fullscreen-lg-down")
        self.assertContains(res, "design_studio/js/doc-viewer.js")
        self.assertContains(res, "design_studio/vendor/pdfjs/pdf.min.js")

    def test_news_feed_hide_subtitle_does_not_empty_slider_and_title_top_order(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from list_kit.models import Collection, Entry, ListTemplate

        tpl = ListTemplate.objects.create(
            name="News Slider Test",
            slug="news-slider-sub-test",
            content_type="news",
            use_subtitle=True,
            use_cover_image=True,
            ui_style_json={
                "field_visibility": {
                    "subtitle": {"internal": True, "block": False, "detail": True},
                }
            },
        )
        col = Collection.objects.create(title="News", slug="news-slider-sub-col", template=tpl, owner=self.staff, is_public=True)
        tiny_png = SimpleUploadedFile("s.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82", content_type="image/png")
        entry = Entry.objects.create(
            collection=col,
            title="Sichtbarer Slider Titel",
            subtitle="Versteckter Block Untertitel",
            slug="slider-sub-test-entry",
            notes="Ausfuehrlicher Text",
            cover_image=tiny_png,
            visibility="public",
        )
        page = PublicPage.objects.create(title="Slider Testseite", slug="slider-testseite", is_published=True)
        PageBlock.objects.create(
            page=page,
            block_type="news_feed",
            title="Aktuelles",
            config_json={"collection_slug": col.slug, "news_layout": "carousel", "card_order": "title_top"},
        )
        r_page = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(r_page.status_code, 200)
        html = r_page.content.decode("utf-8")
        self.assertIn("Sichtbarer Slider Titel", html)
        self.assertNotIn("Versteckter Block Untertitel", html)
        # Title appears before image when card_order == title_top
        self.assertLess(html.index("Sichtbarer Slider Titel"), html.index(entry.cover_image.url))
        # Detail still shows subtitle
        r_det = self.client.get(reverse("site_kit:news_detail", args=[entry.slug]))
        self.assertContains(r_det, "Versteckter Block Untertitel")

    def test_news_detail_cover_before_gallery_and_slider_cover_only(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from list_kit.models import Collection, Entry, EntryImage, ListTemplate
        from site_kit.views import _record_block_error

        tpl = ListTemplate.objects.create(name="News Gal Test", slug="news-gal-order-tpl", content_type="news", use_cover_image=True, use_image=True)
        col = Collection.objects.create(title="News", slug="news-gal-order-col", template=tpl, owner=self.staff, is_public=True)
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        entry = Entry.objects.create(
            collection=col,
            title="Reihenfolge News",
            slug="reihenfolge-news",
            notes="Artikeltext",
            cover_image=SimpleUploadedFile("titelbild_first.png", png_bytes, content_type="image/png"),
            visibility="public",
        )
        gal = EntryImage.objects.create(entry=entry, image=SimpleUploadedFile("galerie_second.png", png_bytes, content_type="image/png"), caption="Zusatzfoto")
        r_det = self.client.get(reverse("site_kit:news_detail", args=[entry.slug]))
        html_det = r_det.content.decode("utf-8")
        self.assertLess(html_det.index(entry.cover_image.url), html_det.index(gal.resolved_url))

        # Entry without cover image, only gallery image: cover_only hides gallery in slider, cover_or_gallery shows it
        no_cov = Entry.objects.create(collection=col, title="Ohne Titelbild", slug="ohne-titelbild-news", notes="Text", visibility="public")
        gal2 = EntryImage.objects.create(entry=no_cov, image=SimpleUploadedFile("only_gal_img.png", png_bytes, content_type="image/png"))
        page = PublicPage.objects.create(title="Gal Src Test", slug="gal-src-test", is_published=True)
        blk = PageBlock.objects.create(page=page, block_type="news_feed", title="News", config_json={"collection_slug": col.slug, "news_image_source": "cover_only"})
        r_only = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertNotContains(r_only, gal2.resolved_url)
        blk.config_json = {"collection_slug": col.slug, "news_image_source": "cover_or_gallery"}
        blk.save()
        r_fb = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertContains(r_fb, gal2.resolved_url)

        # Admin-only block error banner
        d_anon, d_staff = {}, {}
        _record_block_error(d_anon, None, "test", ValueError("boom"))
        self.assertNotIn("block_error", d_anon)
        req_staff = type("R", (), {"user": self.staff})()
        _record_block_error(d_staff, req_staff, "test", ValueError("boom"))
        self.assertIn("boom", d_staff.get("block_error", ""))

    def test_page_editor_block_modals_have_unique_media_picker_ids(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Picker Test", slug="picker-id-test", is_published=True)
        b1 = PageBlock.objects.create(page=p, block_type="hero", title="Hero 1", position=1)
        b2 = PageBlock.objects.create(page=p, block_type="text_image", title="Text 2", position=2)
        res = self.client.get(reverse("site_kit:page_edit", args=[p.id]))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, f'id="dsMpId-bg-{b1.id}"')
        self.assertContains(res, f'id="dsMpId-blk-{b1.id}"')
        self.assertContains(res, f'id="dsMpId-bg-{b2.id}"')
        self.assertContains(res, f'id="dsMpId-blk-{b2.id}"')

    def test_bg_image_overlay_none_respects_theme_dark_mode_text_color(self):
        b_none = PageBlock(block_type="hero", config_json={"bg_image_url": "/media/deco.svg", "bg_overlay": "none", "bg_position": "right bottom", "bg_size": "auto 40%"})
        self.assertNotIn("text-dark", b_none.card_wrapper_class)
        self.assertNotIn("text-white", b_none.card_wrapper_class)
        self.assertIn("background-image: url('/media/deco.svg') !important;", b_none.card_wrapper_style)
        self.assertNotIn("background-color:", b_none.card_wrapper_style)

        b_light = PageBlock(block_type="hero", config_json={"bg_image_url": "/media/deco.svg", "bg_overlay": "light"})
        self.assertIn("text-dark", b_light.card_wrapper_class)

        b_dark = PageBlock(block_type="hero", config_json={"bg_image_url": "/media/deco.svg", "bg_overlay": "dark"})
        self.assertIn("text-white", b_dark.card_wrapper_class)

    def test_member_artwork_detail_public_access_and_gallery_link(self):
        from django.contrib.auth import get_user_model
        from list_kit.models import Collection, ListTemplate, Entry

        User = get_user_model()
        artist = User.objects.create_user(username="kuenstler1", first_name="Anna", last_name="Malerin", password="pw")
        tpl, _ = ListTemplate.objects.get_or_create(
            slug="meine-werke-tpl",
            defaults={"name": "Meine Werke", "content_type": "list"},
        )
        col = Collection.objects.create(
            template=tpl,
            title="Meine Werke (Anna)",
            slug="meine-werke-anna-det-test",
            is_public=False,
            owner=artist,
        )
        long_text = "Ein sehr ausfuehrlicher Hintergrundtext zum Kunstwerk mit vielen Details fuer die Detailseite."
        pub_entry = Entry.objects.create(
            collection=col,
            title="Keimzelle Detailtest",
            notes=long_text,
            visibility="public",
            created_by=artist,
        )
        members_entry = Entry.objects.create(
            collection=col,
            title="Internes Werk",
            notes="Nur intern",
            visibility="members",
            created_by=artist,
        )
        page = PublicPage.objects.create(title="Kunstgalerie", slug="kunstgalerie-det-test", is_published=True)
        PageBlock.objects.create(page=page, block_type="artwork_gallery", title="Werke unserer Mitglieder")

        detail_url = reverse("site_kit:collection_entry_detail", args=[pub_entry.id])
        r_gal = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(r_gal.status_code, 200)
        self.assertContains(r_gal, detail_url)
        self.assertContains(r_gal, "Details ansehen")

        r_det = self.client.get(detail_url)
        self.assertEqual(r_det.status_code, 200)
        self.assertContains(r_det, long_text)
        self.assertContains(r_det, "Mitglieder-Werk")
        self.assertContains(r_det, "Anna Malerin")

        r_priv = self.client.get(reverse("site_kit:collection_entry_detail", args=[members_entry.id]))
        self.assertEqual(r_priv.status_code, 404)

    def test_images_hub_and_media_asset_scopes(self):
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from design_studio.models import MediaAsset
        from design_studio.views import _visible_media_queryset
        from list_kit.models import Collection, ListTemplate, Entry

        User = get_user_model()
        m1 = User.objects.create_user(username="member_a", first_name="Clara", last_name="Kunst", password="pw")
        m2 = User.objects.create_user(username="member_b", password="pw")

        a_priv = MediaAsset.objects.create(title="Privatwerk", file="x/p.webp", uploaded_by=m1, scope="private", tags="Acryl, Rot")
        a_edit = MediaAsset.objects.create(title="Redaktion", file="x/e.webp", uploaded_by=self.staff, scope="editorial")
        a_shared = MediaAsset.objects.create(title="Vereinslogo", file="x/s.webp", uploaded_by=self.staff, scope="shared")

        m1_ids = set(_visible_media_queryset(m1).values_list("id", flat=True))
        m2_ids = set(_visible_media_queryset(m2).values_list("id", flat=True))
        staff_ids = set(_visible_media_queryset(self.staff).values_list("id", flat=True))

        self.assertIn(a_priv.id, m1_ids)
        self.assertIn(a_shared.id, m1_ids)
        self.assertNotIn(a_edit.id, m1_ids)
        self.assertNotIn(a_priv.id, m2_ids)
        self.assertIn(a_shared.id, m2_ids)
        self.assertIn(a_edit.id, staff_ids)
        self.assertIn(a_shared.id, staff_ids)
        self.assertNotIn(a_priv.id, staff_ids)

        tpl, _ = ListTemplate.objects.get_or_create(slug="meine-werke-tpl", defaults={"name": "Meine Werke", "content_type": "list"})
        col = Collection.objects.create(template=tpl, title="Meine Werke (Clara)", slug="meine-werke-clara-hub", is_public=False, owner=m1)
        Entry.objects.create(
            collection=col,
            title="Sonnenuntergang",
            visibility="public",
            is_pinned=True,
            cover_media_asset=a_priv,
            created_by=m1,
        )

        r_hub = self.client.get(reverse("site_kit:images_hub"))
        self.assertEqual(r_hub.status_code, 200)
        self.assertContains(r_hub, "Sonnenuntergang")
        self.assertContains(r_hub, "Clara Kunst")
        self.assertContains(r_hub, "site-masonry-grid")
        self.assertContains(r_hub, "#Acryl")

        r_grid = self.client.get(reverse("site_kit:images_hub") + "?ansicht=grid_3&tag=Acryl")
        self.assertEqual(r_grid.status_code, 200)
        self.assertContains(r_grid, "Sonnenuntergang")
        self.assertNotContains(r_grid, "site-masonry-grid")

        # Public fotoalbum gallery (content_type="list", use_image=True) must appear under quelle=galerien
        gal_tpl, _ = ListTemplate.objects.get_or_create(slug="fotoalbum", defaults={"name": "Fotoalbum", "content_type": "list", "use_image": True})
        gal_col = Collection.objects.create(template=gal_tpl, title="Atelier-Galerie", slug="atelier-galerie-hub", is_public=True, owner=self.staff)
        Entry.objects.create(collection=gal_col, title="Bildhauern Kurs", visibility="public", cover_media_asset=a_edit)
        r_gal_only = self.client.get(reverse("site_kit:images_hub") + "?quelle=galerien")
        self.assertEqual(r_gal_only.status_code, 200)
        self.assertContains(r_gal_only, "Bildhauern Kurs")
        self.assertNotContains(r_gal_only, "Sonnenuntergang")

        # Save images settings in manage view
        self.client.force_login(self.staff)
        r_save = self.client.post(reverse("site_kit:manage"), {
            "action": "save_images_settings",
            "images_layout": "grid_4",
            "images_per_page": "24",
            "images_include_galleries": "on",
            "images_include_artworks": "on",
            "images_show_filters": "on",
            "images_show_switcher": "on",
        })
        self.assertEqual(r_save.status_code, 302)
        self.assertEqual(SiteConfig.get_solo().feeds_config_json.get("images_layout"), "grid_4")

    def test_page_slug_rename_and_bilder_system_menu_coexistence(self):
        from site_kit.views import get_web_menu_studio_context

        custom_bilder = PublicPage.objects.create(title="Alte Bilder", slug="bilder", is_published=True, show_in_nav=True)
        sc = SiteConfig.get_solo()
        sc.nav_config_json = {"items": {"page:bilder": {"label": "Alte Bilder", "visible": True, "order": 25}}}
        sc.save(update_fields=["nav_config_json"])

        keys = [i["key"] for i in get_web_menu_studio_context()["web_menu_studio_items"]]
        self.assertIn("bilder", keys)
        self.assertIn("page:bilder", keys)

        self.client.force_login(self.staff)
        # Rename slug bilder -> impressionen
        res = self.client.post(reverse("site_kit:page_edit", args=[custom_bilder.id]), {
            "action": "save_page",
            "title": "Impressionen",
            "slug": "impressionen",
            "is_published": "on",
            "show_in_nav": "on",
        })
        self.assertEqual(res.status_code, 302)
        custom_bilder.refresh_from_db()
        self.assertEqual(custom_bilder.slug, "impressionen")
        sc.refresh_from_db()
        self.assertIn("page:impressionen", sc.nav_config_json.get("items", {}))
        self.assertNotIn("page:bilder", sc.nav_config_json.get("items", {}))

        # Reserved slug blocked
        res_bad = self.client.post(reverse("site_kit:page_edit", args=[custom_bilder.id]), {
            "action": "save_page",
            "title": "Impressionen",
            "slug": "sys-bilder",
            "is_published": "on",
        })
        self.assertEqual(res_bad.status_code, 302)
        custom_bilder.refresh_from_db()
        self.assertEqual(custom_bilder.slug, "impressionen")

    def test_print_studio_page_breaks_and_fold_templates(self):
        import json as _json
        from types import SimpleNamespace
        from django.template.loader import render_to_string
        from cal_kit.models import Program
        from site_kit.views import _get_program_print_config, _build_fold_sheets, _build_program_print_context

        sc = SiteConfig.get_solo()
        # Alias booklet -> fold_a5 and safe_margin_mm clamping (min 6 mm)
        sc.program_print_config_json = {
            "layout": "booklet",
            "safe_margin_mm": "2",
            "margin_top_mm": "3",
            "margin_bottom_mm": "50",
            "break_avoid_inside": False,
            "break_before_categories": True,
            "break_before_offering_ids": ["11"],
            "fold_marks": True,
        }
        sc.save(update_fields=["program_print_config_json"])
        cfg = _get_program_print_config(sc)
        self.assertEqual(cfg["layout"], "fold_a5")
        self.assertEqual(cfg["safe_margin_mm"], "6")
        self.assertEqual(cfg["margin_top_mm"], "6")
        self.assertEqual(cfg["margin_bottom_mm"], "35")
        self.assertFalse(cfg["break_avoid_inside"])
        self.assertTrue(cfg["break_before_categories"])
        self.assertEqual(cfg["break_before_offering_ids"], ["11"])
        self.assertTrue(cfg["fold_marks"])

        # Fold imposition geometry (exactly 2 sheets with exact page order & mm widths)
        fake_groups = [
            {
                "name": "Kat A",
                "items": [
                    {"offering": SimpleNamespace(id=1, title="Kurs 1"), "description_text": "Kurz", "events": []},
                    {"offering": SimpleNamespace(id=2, title="Kurs 2"), "description_text": "Kurz", "events": []},
                ],
            }
        ]
        s_a5 = _build_fold_sheets(fake_groups, {**cfg, "layout": "fold_a5", "break_before_offering_ids": ["2"]})
        self.assertEqual(len(s_a5), 2)
        self.assertEqual([(p["num"], p["width"]) for p in s_a5[0]], [(4, 148.5), (1, 148.5)])
        self.assertEqual([(p["num"], p["width"]) for p in s_a5[1]], [(2, 148.5), (3, 148.5)])
        # Manual break pushed Kurs 2 onto panel 2
        p2_ids = [e["item"]["offering"].id for e in s_a5[1][0]["entries"] if e["kind"] == "item"]
        self.assertEqual(p2_ids, [2])

        s_wickel = _build_fold_sheets(fake_groups, {**cfg, "layout": "fold_din_wickel"})
        self.assertEqual([(p["num"], p["width"]) for p in s_wickel[0]], [(5, 97), (6, 100), (1, 100)])
        self.assertEqual([(p["num"], p["width"]) for p in s_wickel[1]], [(2, 100), (3, 100), (4, 97)])

        s_zick = _build_fold_sheets(fake_groups, {**cfg, "layout": "fold_din_zickzack"})
        self.assertEqual([(p["num"], p["width"]) for p in s_zick[0]], [(5, 99), (6, 99), (1, 99)])
        self.assertEqual([(p["num"], p["width"]) for p in s_zick[1]], [(2, 99), (3, 99), (4, 99)])

        # Simplex mode for fold templates -> linear order [1|2], [3|4] and [1|2|3], [4|5|6]
        s_a5_sim = _build_fold_sheets(fake_groups, {**cfg, "layout": "fold_a5", "booklet_print_mode": "simplex"})
        self.assertEqual([[p["num"] for p in sh] for sh in s_a5_sim], [[1, 2], [3, 4]])
        s_w_sim = _build_fold_sheets(fake_groups, {**cfg, "layout": "fold_din_wickel", "booklet_print_mode": "simplex"})
        self.assertEqual([[p["num"] for p in sh] for sh in s_w_sim], [[1, 2, 3], [4, 5, 6]])

        # Studio view & JSON save + PDF template rendering
        Program.objects.get_or_create(slug="jahresprogramm", defaults={"title": "Jahresprogramm", "is_public": True})
        self.client.force_login(self.staff)
        url = reverse("site_kit:program_detail_print_studio", kwargs={"program_slug": "jahresprogramm"})
        r_post = self.client.post(
            url,
            data=_json.dumps({
                "layout": "fold_din_wickel",
                "fold_marks": True,
                "safe_margin_mm": "8",
                "break_avoid_inside": True,
                "break_before_categories": True,
                "break_before_offering_ids": ["99"],
                "_save_scope": "program",
            }),
            content_type="application/json",
        )
        self.assertEqual(r_post.status_code, 200)
        self.assertTrue(r_post.json().get("ok"))

        r_get = self.client.get(url)
        self.assertEqual(r_get.status_code, 200)
        for needle in ("fold_a5", "fold_din_wickel", "fold_din_zickzack", "An kurzer Kante spiegeln", "pbSafeMargin", "break_before_categories", "pbFoldStage"):
            self.assertContains(r_get, needle)

        # Render server-side PDF template in fold mode -> exactly 2 fold-sheets + A4 landscape + images + notes/contact/terms
        req = r_get.wsgi_request
        ctx = _build_program_print_context(req, program_slug="jahresprogramm", studio_mode=False)
        ctx["print_cfg"]["cover_image_url"] = "/media/test-cover.jpg"
        ctx["print_cfg"]["terms_bank"] = "DE12 3456 7890"
        ctx["fold_sheets"][0][2]["entries"] = [{
            "kind": "item",
            "item": {
                "offering": SimpleNamespace(id=77, title="Aquarell", resolved_image_url="/media/kurs-77.jpg", instructor_name="", fee_amount=None, fee_non_member=None, bring_along_note="Pinsel", material_note="", responsible_name="Frau Test"),
                "description_text": "Farben",
                "events": [],
                "responsible_person": None,
            },
        }]
        html = render_to_string("site_kit/annual_program_pdf.html", ctx)
        self.assertIn("size: A4 landscape;", html)
        self.assertEqual(html.count('class="fold-sheet'), 2)
        self.assertIn("fold-mark-edge", html)
        self.assertIn("/media/test-cover.jpg", html)
        self.assertIn("/media/kurs-77.jpg", html)
        self.assertIn("fold-item-img-side", html)
        self.assertIn("Pinsel", html)
        self.assertIn("Frau Test", html)
        self.assertIn("DE12 3456 7890", html)
        self.assertContains(r_get, "pb-f-img-right")

        # New booklet_a5 layout: duplex saddle-stitch imposition (with toc + separate terms & about) & simplex linear order
        from site_kit.views import _build_booklet_sheets
        five_items = [{
            "name": "Kat",
            "items": [
                {"offering": SimpleNamespace(id=i, title=f"Kurs {i}", resolved_image_url=f"/media/k{i}.jpg", category=None, instructor_name="", bring_along_note="", material_note="", fee_amount=None, fee_non_member=None, fee_reduced=None, responsible_name=""), "description_text": "Text", "events": [], "responsible_person": None}
                for i in range(1, 6)
            ],
        }]
        b_cfg = {**cfg, "layout": "booklet_a5", "booklet_print_mode": "duplex", "show_cover": True, "show_toc": True, "show_terms": True, "show_about": True, "group_by_category": True}
        b_dup = _build_booklet_sheets(five_items, b_cfg)
        # 1 cover + 1 toc + 5 items + 1 terms + 1 about = 9 -> padded to 12 (blanks on S.9-11, about on S.12)
        self.assertEqual(len(b_dup), 6)
        self.assertEqual([[p["num"] for p in sh] for sh in b_dup[:2]], [[12, 1], [2, 11]])
        self.assertEqual(b_dup[0][0]["page"]["kind"], "about")
        self.assertEqual(b_dup[0][1]["page"]["kind"], "cover")
        self.assertEqual(b_dup[1][0]["page"]["kind"], "toc")
        self.assertEqual(b_dup[1][1]["page"]["kind"], "blank")

        b_sim = _build_booklet_sheets(five_items, {**b_cfg, "booklet_print_mode": "simplex", "show_toc": False, "show_about": False})
        self.assertEqual([[p["num"] for p in sh] for sh in b_sim], [[1, 2], [3, 4], [5, 6], [7, 8]])

        # Render booklet_a5 in annual_program_pdf.html & studio view
        ctx_b = dict(ctx, is_fold=False, is_booklet=True, is_landscape_sheet=True, booklet_sheets=b_dup, print_cfg=b_cfg)
        html_b = render_to_string("site_kit/annual_program_pdf.html", ctx_b)
        self.assertIn("size: A4 landscape;", html_b)
        self.assertEqual(html_b.count('class="fold-sheet'), 6)
        self.assertIn("booklet-card", html_b)
        self.assertIn("booklet-cat", html_b)
        self.assertIn("Programm-Übersicht", html_b)
        self.assertIn("bk-rows", html_b)
        self.assertIn("/media/k1.jpg", html_b)
        self.assertContains(r_get, "booklet_a5")
        self.assertContains(r_get, "pbBookletMode")
        self.assertContains(r_get, "pb-bk-flow")
        self.assertContains(r_get, "pbMarginTop")
        self.assertContains(r_get, "pbMarginBottom")
        self.assertContains(r_get, "pb-fold-panel-inner")
        self.assertContains(r_get, "pbActiveLayoutBadge")
        self.assertContains(r_get, "pbAccLayoutName")

    def test_public_forms_render_list_kit_antispam_fields(self):
        from list_kit.models import Collection, ListTemplate

        tpl = ListTemplate.objects.create(
            name="Kontakt Anti-Spam",
            slug="kontakt-antispam-test",
            content_type="form_inbox",
            custom_fields_json=[],
        )
        col = Collection.objects.create(
            title="Kontaktformular",
            slug="kontakt-antispam-col",
            template=tpl,
            owner=self.staff,
            is_public=True,
            allow_public_submit=True,
        )
        # 1. Standalone public_form.html
        r_form = self.client.get(reverse("site_kit:public_form", args=[col.slug]))
        self.assertEqual(r_form.status_code, 200)
        self.assertContains(r_form, 'name="_lk_website"')
        self.assertContains(r_form, 'name="_lk_token"')
        self.assertContains(r_form, 'name="_lk_pow"')
        self.assertContains(r_form, 'name="_lk_math"')

        # 2. Embedded public_form block in _block.html
        page = PublicPage.objects.create(title="Kontaktseite", slug="kontakt-antispam-page", is_published=True)
        PageBlock.objects.create(
            page=page,
            block_type="public_form",
            title="Schreib uns",
            config_json={"collection_slug": col.slug},
            position=1,
        )
        r_page = self.client.get(reverse("site_kit:page_detail", args=[page.slug]))
        self.assertEqual(r_page.status_code, 200)
        self.assertContains(r_page, 'name="_lk_website"')
        self.assertContains(r_page, 'name="_lk_token"')
        self.assertContains(r_page, 'name="_lk_pow"')

        # 3. event_registration.html
        r_reg = self.client.get(reverse("site_kit:event_registration"))
        self.assertEqual(r_reg.status_code, 200)
        self.assertContains(r_reg, 'name="_lk_website"')
        self.assertContains(r_reg, 'name="_lk_token"')
        self.assertContains(r_reg, 'name="_lk_pow"')

    def test_manage_preserves_default_genre_and_home_skips_system_pages(self):
        cfg = SiteConfig.get_solo()
        cfg.default_genre = "natur"
        cfg.save(update_fields=["default_genre"])

        from django.contrib.auth import get_user_model
        admin_user = get_user_model().objects.create_user(
            username="__test_site_admin", password="pw", is_staff=True, is_superuser=True
        )
        self.client.force_login(admin_user)
        resp = self.client.post(reverse("site_kit:manage"), {
            "site_name": "Gedenken Test",
            "tagline": "Ruhige Startseite",
            "container_width": "standard",
            "page_margin": "normal",
            "block_header_style": "clean",
            "home_nav_mode": "icon_text",
            "home_nav_label": "Start",
        })
        self.assertEqual(resp.status_code, 302)
        self.assertIn("tab=settings", resp["Location"])
        cfg.refresh_from_db()
        self.assertEqual(cfg.default_genre, "natur")

        # home_view must never fall back to system page 'programm'
        PublicPage.objects.filter(is_home=True).update(is_home=False)
        PublicPage.objects.get_or_create(
            slug="programm",
            defaults={"title": "Angebote & Programme", "is_published": True, "show_in_nav": False},
        )
        r_home = self.client.get(reverse("site_kit:home"))
        self.assertEqual(r_home.status_code, 200)
        self.assertIsNone(r_home.context["page"])
        self.assertNotContains(r_home, "Aktuell sind keine öffentlichen Angebote")

    def test_legal_markdown_formatting_and_xss_protection(self):
        cfg = SiteConfig.get_solo()
        cfg.imprint_text = "# Anbieter\n\n## Kontakt\n\n**Wichtig** *Hinweis*\n\n- Punkt 1\n- Punkt 2\n\n---\n\n<script>alert(1)</script>"
        cfg.privacy_text = "# Datenschutz\n\n- Punkt A\n- Punkt B"
        cfg.save(update_fields=["imprint_text", "privacy_text"])

        r_imp = self.client.get(reverse("site_kit:imprint"))
        self.assertEqual(r_imp.status_code, 200)
        self.assertContains(r_imp, '<h2 class="h4 fw-bold mt-4 mb-2">Anbieter</h2>')
        self.assertContains(r_imp, '<h3 class="h5 fw-semibold mt-3 mb-2">Kontakt</h3>')
        self.assertContains(r_imp, "<strong>Wichtig</strong>")
        self.assertContains(r_imp, "<em>Hinweis</em>")
        self.assertContains(r_imp, "<li>Punkt 1</li>")
        self.assertContains(r_imp, '<hr class="my-4 opacity-25">')
        self.assertNotContains(r_imp, "<script>alert(1)</script>")
        self.assertContains(r_imp, "&lt;script&gt;alert(1)&lt;/script&gt;")

        r_priv = self.client.get(reverse("site_kit:privacy"))
        self.assertEqual(r_priv.status_code, 200)
        self.assertContains(r_priv, '<h2 class="h4 fw-bold mt-4 mb-2">Datenschutz</h2>')
        self.assertContains(r_priv, "<li>Punkt A</li>")

    def test_block_text_align_hero_and_text_image(self):
        p = PublicPage.objects.create(title="Align Test", slug="align-test", is_published=True)
        PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Mittiger Hero",
            config_json={"text_align": "center"},
            position=1,
        )
        PageBlock.objects.create(
            page=p,
            block_type="text_image",
            title="Rechter Text",
            body="Beispiel",
            config_json={"text_align": "right"},
            position=2,
        )
        r = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "text-center")
        self.assertContains(r, "text-end")

    def test_block_image_flat_removes_shadow(self):
        p = PublicPage.objects.create(title="Flat Image Test", slug="flat-image-test", is_published=True)
        b_shadow = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Hero mit Schatten",
            image_url="https://example.com/logo.png",
            config_json={"image_shape": "rounded", "image_flat": False},
            position=1,
        )
        b_flat = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Hero Flat",
            image_url="https://example.com/logo.png",
            config_json={"image_shape": "circle", "image_flat": True},
            position=2,
        )
        self.assertEqual(b_shadow.image_shape_class, "rounded-4 shadow-sm")
        self.assertEqual(b_flat.image_shape_class, "rounded-circle")
        r = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'img-fluid rounded-4 shadow-sm')
        self.assertContains(r, 'img-fluid rounded-circle"')

    def test_home_page_slug_redirects_to_root(self):
        p = PublicPage.objects.create(title="Startseite", slug="startseite", is_home=True, is_published=True)
        r = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertRedirects(r, reverse("site_kit:home"), fetch_redirect_response=False)
        p.is_published = False
        p.save(update_fields=["is_published"])
        r_anon = self.client.get(reverse("site_kit:page_detail", args=[p.slug]))
        self.assertEqual(r_anon.status_code, 404)

    def test_add_rich_html_block_has_own_textarea_and_saves_body(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Rich HTML Test", slug="rich-html-test", is_published=True)
        prev = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Vorheriger Block",
            body="Unveraendert",
            position=10,
        )
        r_get = self.client.get(reverse("site_kit:page_edit", args=[p.pk]))
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, 'id="addWysiwygTextarea"')
        r_post = self.client.post(
            reverse("site_kit:page_edit", args=[p.pk]),
            {
                "action": "add_block",
                "block_type": "rich_html",
                "title": "PayPal",
                "body": '<p><a href="https://paypal.me/test" class="btn btn-primary">Test</a></p>',
                "layout_fields_present": "1",
            },
        )
        self.assertEqual(r_post.status_code, 302)
        prev.refresh_from_db()
        self.assertEqual(prev.body, "Unveraendert")
        added = p.blocks.exclude(pk=prev.pk).get()
        self.assertEqual(added.block_type, "rich_html")
        self.assertEqual(added.title, "PayPal")
        self.assertIn("https://paypal.me/test", added.body)

    def test_edit_rich_html_block_preserves_body_on_layout_update(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Preserve HTML", slug="preserve-html", is_published=True)
        raw = '<table class="table table-sm"><tbody><tr><th>IBAN</th><td><span class="font-monospace">DE12</span></td></tr></tbody></table>'
        blk = PageBlock.objects.create(
            page=p,
            block_type="rich_html",
            title="Überweisung",
            body=raw,
            position=10,
        )
        r_get = self.client.get(reverse("site_kit:page_edit", args=[p.pk]))
        self.assertEqual(r_get.status_code, 200)
        self.assertContains(r_get, "if (!dirtyBlocks.has(inlineForm)) return;")
        self.assertContains(r_get, "let editorDirty = false;")
        self.assertNotContains(r_get, f'id="cteRichBody-{blk.pk}"')
        self.assertContains(r_get, f'Block #{blk.pk} bearbeiten')
        r_post = self.client.post(
            reverse("site_kit:page_edit", args=[p.pk]),
            {
                "action": "edit_block",
                "block_id": str(blk.pk),
                "title": "Überweisung",
                "body": raw,
                "image_flat": "on",
                "layout_fields_present": "1",
            },
        )
        self.assertEqual(r_post.status_code, 302)
        blk.refresh_from_db()
        self.assertTrue(blk.image_flat)
        self.assertIn('<table class="table table-sm">', blk.body)
        self.assertIn("font-monospace", blk.body)

    def test_clear_block_image_removes_all_sources_including_rich_html(self):
        self.client.force_login(self.staff)
        p = PublicPage.objects.create(title="Img Clear Test", slug="img-clear-test", is_published=True)
        blk = PageBlock.objects.create(
            page=p,
            block_type="rich_html",
            title="Mit kaputter URL",
            image_url="https://example.invalid/broken.png",
            body="<p>Bleibt erhalten</p>",
            position=10,
        )
        # 1) remove_image=1 via edit_block clears image_url too for rich_html
        r1 = self.client.post(
            reverse("site_kit:page_edit", args=[p.pk]),
            {
                "action": "edit_block",
                "block_id": str(blk.pk),
                "title": blk.title,
                "body": blk.body,
                "remove_image": "1",
                "image_url": blk.image_url,
                "layout_fields_present": "1",
            },
        )
        self.assertEqual(r1.status_code, 302)
        blk.refresh_from_db()
        self.assertEqual(blk.image_url, "")
        self.assertIsNone(blk.media_asset)
        self.assertIn("Bleibt erhalten", blk.body)

        # 2) dedicated clear_block_image action clears everything without touching body
        blk.image_url = "https://example.invalid/still-broken.png"
        blk.save(update_fields=["image_url"])
        r2 = self.client.post(
            reverse("site_kit:page_edit", args=[p.pk]),
            {"action": "clear_block_image", "block_id": str(blk.pk)},
        )
        self.assertEqual(r2.status_code, 302)
        blk.refresh_from_db()
        self.assertEqual(blk.image_url, "")
        self.assertIsNone(blk.media_asset)
        self.assertIn("Bleibt erhalten", blk.body)

    def test_hero_art_direction_disabled_for_logo_or_auto_aspect(self):
        p = PublicPage.objects.create(title="Hero AD Test", slug="hero-ad-test", is_published=True)
        b_logo = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Logo",
            config_json={"image_size": "md", "image_aspect": "auto", "image_flat": True},
            position=1,
        )
        b_banner = PageBlock.objects.create(
            page=p,
            block_type="hero",
            title="Banner",
            config_json={"image_size": "full", "image_aspect": "landscape", "image_flat": False},
            position=2,
        )
        self.assertFalse(b_logo.hero_art_direction)
        self.assertTrue(b_banner.hero_art_direction)









if __name__ == "__main__":
    import unittest
    from django.test.runner import DiscoverRunner
    from django.test.utils import setup_test_environment, teardown_test_environment

    setup_test_environment()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SiteKitTests)
    runner = DiscoverRunner(verbosity=2)
    old = runner.setup_databases()
    result = runner.run_suite(suite)
    runner.teardown_databases(old)
    teardown_test_environment()
    sys.exit(0 if result.wasSuccessful() else 1)
