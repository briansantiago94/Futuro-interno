from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from . import test_isolation  # noqa: F401
from .models import AppUser


class BaseLayoutTests(TestCase):
    def login(self, role):
        user = AppUser.objects.create(name=f"Usuario {role}", role=role, requires_password=False)
        response = self.client.post("/ingresar/", {"user_id": user.pk})
        self.assertEqual(response.status_code, 302)
        return user

    def test_admin_navigation_is_grouped_and_links_access_reports(self):
        self.login(AppUser.ROLE_ADMIN)
        response = self.client.get("/")
        self.assertContains(response, 'class="skip-link" href="#main-content"')
        self.assertContains(response, 'aria-label="Navegación principal"')
        self.assertContains(response, 'aria-controls="main-nav"')
        self.assertContains(response, 'id="nav-porteria"')
        self.assertContains(response, 'id="nav-reportes"')
        self.assertContains(response, f'href="{reverse("access_report_monthly")}"')
        self.assertContains(response, f'href="{reverse("access_report_yearly")}"')
        self.assertContains(response, f'href="{reverse("user_list")}"')
        self.assertContains(response, 'data-time-zone="America/Argentina/Buenos_Aires"')

    def test_operator_navigation_only_shows_gate_modules(self):
        self.login(AppUser.ROLE_OPERATOR)
        response = self.client.get("/")
        self.assertContains(response, f'href="{reverse("departure_create")}"')
        self.assertContains(response, f'href="{reverse("entry_list")}"')
        self.assertNotContains(response, 'id="nav-reportes"')
        self.assertNotContains(response, f'href="{reverse("access_history")}"')
        self.assertNotContains(response, 'class="header-menu settings-menu"')

    def test_errors_and_warnings_stay_while_success_messages_dismiss(self):
        html = render_to_string("flota/_messages.html", {"messages": [
            Message(constants.SUCCESS, "Salida registrada."),
            Message(constants.ERROR, "No se pudo guardar."),
            Message(constants.WARNING, "Revisá el kilometraje."),
        ]})
        self.assertIn('aria-live="polite"', html)
        self.assertIn('data-dismiss-delay="3500"', html)
        self.assertEqual(html.count('data-persistent="true"'), 2)
        self.assertEqual(html.count('role="alert"'), 2)
        success = html.split("Salida registrada.")[0].rsplit("<div", 1)[1]
        self.assertNotIn("data-persistent", success)

    def test_components_have_no_inline_styles(self):
        for template in ("flota/base.html", "flota/_messages.html", "flota/_pagination.html", "flota/_empty.html"):
            with self.subTest(template=template):
                source = open(self.template_path(template), encoding="utf-8").read()
                self.assertNotIn("<style", source)
                self.assertNotIn('style="', source)

    @staticmethod
    def template_path(name):
        from django.template import engines
        return engines["django"].engine.find_template(name)[0].origin.name
