from django.test import Client

from . import test_isolation  # noqa: F401
from .models import AppUser
from .templatetags.flota_nav import mark_current
from .tests import SeededCatalogTestCase

NAV = (
    '<details class="sidebar-module"><summary class="module-heading" aria-label="Flota"></summary>'
    '<a class="nav-link" href="/historial-completo/" data-nav-match="/historial/ /movimientos/">Historial</a>'
    '<a class="nav-link" href="/reportes/">Reportes</a></details>'
    '<details class="sidebar-module"><summary class="module-heading" aria-label="Personal"></summary>'
    '<a class="nav-link" href="/asistencia/">Control</a>'
    '<a class="nav-link" href="/asistencia/personal/">Lista</a>'
    '<a class="nav-link" href="/reportes/?section=asistencia">Reportes</a></details>'
)


class SidebarCurrentTests(SeededCatalogTestCase):
    """El menú llega marcado desde el servidor: no hay un cuadro sin resaltar."""

    def current(self, path, section=None):
        html = mark_current(NAV, path, section)
        links = [part.split(">")[1].split("<")[0] for part in html.split('aria-current="page"')[1:]]
        modules = [part.split('aria-label="')[1].split('"')[0] for part in html.split("module-heading is-current")[1:]]
        return links, modules

    def test_longest_match_wins(self):
        self.assertEqual(self.current("/asistencia/personal/3/"), (["Lista"], ["Personal"]))
        self.assertEqual(self.current("/asistencia/"), (["Control"], ["Personal"]))

    def test_extra_prefixes_and_sections(self):
        self.assertEqual(self.current("/historial/"), (["Historial"], ["Flota"]))
        self.assertEqual(self.current("/reportes/"), (["Reportes"], ["Flota"]))
        self.assertEqual(self.current("/reportes/", "asistencia"), (["Reportes"], ["Personal"]))

    def test_no_match_leaves_menu_untouched(self):
        self.assertEqual(mark_current(NAV, "/ingresar/", None), NAV)

    def test_rendered_page_marks_current_link_and_module(self):
        user = AppUser.objects.get(name="Kevin")
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        client = Client()
        client.post("/ingresar/", {"user_id": user.pk})
        page = client.get("/vehiculos/").content.decode()
        self.assertIn('href="/vehiculos/" aria-current="page"', page)
        self.assertIn('class="module-heading is-current" id="nav-porteria"', page)
        history = client.get("/historial-completo/").content.decode()
        self.assertIn('data-export-kind="xlsx"', history)
