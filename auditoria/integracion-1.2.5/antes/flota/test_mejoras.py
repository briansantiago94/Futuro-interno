from datetime import datetime
from io import BytesIO
from unittest.mock import patch
import zipfile
from xml.etree import ElementTree

from django.http import HttpResponse
from django.test import TestCase
from django.utils import timezone

from . import test_isolation  # noqa: F401
from .forms import AccessEntryEditForm, AccessEntryForm, DepartureForm
from .models import AccessEntry, AppUser, Movement, Vehicle, WorkSite
from .reports import month_period
from .views import toll_pdf_rows


MISLEADING_DRIVER_ERROR = "Elegí un chofer habitual o escribí otro chofer."
# Texto externo que no contiene nombres, patentes ni alias de la flota sembrada.
EXTERNAL_VEHICLE = "CAMION VOLVO FH16 BLANCO CON SEMIRREMOLQUE BATEA TRANSPORTES LA PAMPA SRL PATENTE AZ123QQ"


def local_moment(year, month, day, hour=12):
    return timezone.make_aware(datetime(year, month, day, hour))


def long_text(base, length):
    text = base
    while len(text) < length:
        text = f"{text} {base}"
    return text[:length].strip().ljust(length, "X")


class LoginMixin:
    def login(self, name="Kevin"):
        user = AppUser.objects.get(name=name)
        user.requires_password = False
        user.save(update_fields=["requires_password"])
        response = self.client.post("/ingresar/", {"user_id": user.pk})
        self.assertEqual(response.status_code, 302)
        return user


class TollVehicleFilterTests(LoginMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hilux = Vehicle.objects.create(name="Hilux prueba", identifier="ZZ100AA", tracks_mileage=False)
        cls.kangoo = Vehicle.objects.create(name="Kangoo prueba", identifier="ZZ200BB", tracks_mileage=False)
        cls.atego = Vehicle.objects.create(name="Atego prueba", identifier="ZZ300CC", tracks_mileage=False)
        for day, vehicle, destination in [
            (3, cls.hilux, "Obra Norte"),
            (5, cls.hilux, "Obra Norte"),
            (8, cls.kangoo, "Obra Sur"),
            (12, cls.atego, "Obra Este"),
        ]:
            Movement.objects.create(
                vehicle=vehicle,
                driver_name="Chofer de prueba",
                departure_at=local_moment(2026, 3, day),
                return_at=local_moment(2026, 3, day, 18),
                destination=destination,
                is_toll=True,
                toll_load=f"Carga {vehicle.identifier} {day}",
            )
        # Fuera del período y sin peaje: no deben aparecer.
        Movement.objects.create(
            vehicle=cls.hilux, driver_name="Otro", departure_at=local_moment(2026, 4, 2),
            return_at=local_moment(2026, 4, 2, 18), destination="Obra Norte", is_toll=True,
        )
        Movement.objects.create(
            vehicle=cls.kangoo, driver_name="Otro", departure_at=local_moment(2026, 3, 20),
            return_at=local_moment(2026, 3, 20, 18), destination="Obra Sur",
        )

    def march(self):
        return month_period(2026, 3)

    def test_pdf_rows_can_be_filtered_by_one_vehicle(self):
        rows = toll_pdf_rows(*self.march(), vehicles=[self.hilux])
        self.assertEqual(len(rows), 2)
        self.assertEqual({row[1] for row in rows}, {self.hilux.display_name})

    def test_pdf_rows_can_be_filtered_by_several_vehicles(self):
        rows = toll_pdf_rows(*self.march(), vehicles=[self.hilux, self.kangoo])
        self.assertEqual(len(rows), 3)
        self.assertEqual({row[1] for row in rows}, {self.hilux.display_name, self.kangoo.display_name})
        self.assertEqual(len(toll_pdf_rows(*self.march())), 4)

    @patch("flota.views.export_table_pdf")
    def test_pdf_export_includes_only_selected_vehicles_and_names_them(self, export_pdf):
        self.login()
        export_pdf.return_value = HttpResponse("ok")
        response = self.client.get(
            f"/peajes/exportar-pdf/?period=monthly&month=3&year=2026&vehiculo={self.hilux.pk}&vehiculo={self.atego.pk}"
        )
        self.assertEqual(response.status_code, 200)
        title, subtitle, _headers, rows, _filename = export_pdf.call_args.args
        self.assertEqual(title, "Resumen de peajes")
        self.assertIn("Marzo 2026", subtitle)
        self.assertIn(self.hilux.display_name, subtitle)
        self.assertIn(self.atego.display_name, subtitle)
        self.assertNotIn(self.kangoo.display_name, subtitle)
        self.assertEqual({row[1] for row in rows}, {self.hilux.display_name, self.atego.display_name})
        self.assertEqual(len(rows), 3)

    @patch("flota.views.export_table_pdf")
    def test_pdf_export_ignores_invalid_or_missing_vehicle_ids(self, export_pdf):
        self.login()
        export_pdf.return_value = HttpResponse("ok")
        response = self.client.get(
            "/peajes/exportar-pdf/?period=monthly&month=3&year=2026"
            "&vehiculo=abc&vehiculo=999999&vehiculo=-4&vehiculo=²&vehiculo=99999999999999999999999&vehiculo="
        )
        self.assertEqual(response.status_code, 200)
        _title, subtitle, _headers, rows, _filename = export_pdf.call_args.args
        self.assertEqual(subtitle, "Marzo 2026")
        self.assertEqual(len(rows), 4)

        self.client.get(f"/peajes/exportar-pdf/?period=monthly&month=3&year=2026&vehiculo=xyz&vehiculo={self.kangoo.pk}")
        _title, subtitle, _headers, rows, _filename = export_pdf.call_args.args
        self.assertEqual([row[1] for row in rows], [self.kangoo.display_name])
        self.assertIn(self.kangoo.display_name, subtitle)

    def test_filtered_pdf_export_is_a_real_pdf(self):
        self.login()
        response = self.client.get(
            f"/peajes/exportar-pdf/?period=monthly&month=3&year=2026&vehiculo={self.kangoo.pk}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))

    def test_filtered_export_supports_xlsx_docx_and_print(self):
        self.login()
        base = f"/peajes/exportar-pdf/?period=monthly&month=3&year=2026&vehiculo={self.kangoo.pk}"

        xlsx = self.client.get(f"{base}&format=xlsx")
        self.assertEqual(xlsx["Content-Type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.assertIn(".xlsx", xlsx["Content-Disposition"])
        with zipfile.ZipFile(BytesIO(xlsx.content)) as workbook:
            sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
            styles = workbook.read("xl/styles.xml").decode("utf-8")
            self.assertTrue(workbook.read("xl/media/logo.png").startswith(b"\x89PNG"))
        self.assertIn("Carga ZZ200BB 8", sheet)
        self.assertNotIn("Carga ZZ100AA", sheet)
        self.assertIn('showGridLines="0"', sheet)
        self.assertIn('customWidth="1"', sheet)
        self.assertIn('wrapText="1"', styles)
        self.assertIn('FFEEF3EF', styles)

        docx = self.client.get(f"{base}&format=docx")
        self.assertEqual(docx["Content-Type"], "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertIn(".docx", docx["Content-Disposition"])
        with zipfile.ZipFile(BytesIO(docx.content)) as document:
            body = document.read("word/document.xml").decode("utf-8")
            self.assertTrue(document.read("word/media/logo.png").startswith(b"\x89PNG"))
        self.assertIn("Carga ZZ200BB 8", body)
        self.assertNotIn("Carga ZZ100AA", body)
        self.assertIn("w:tblHeader", body)
        self.assertIn("w:cantSplit", body)
        self.assertIn("r:embed=", body)

        printable = self.client.get(f"{base}&format=print")
        self.assertEqual(printable["Content-Type"], "text/html; charset=utf-8")
        self.assertContains(printable, "@page")
        self.assertContains(printable, "Carga ZZ200BB 8")
        self.assertNotContains(printable, "Carga ZZ100AA")

    def test_long_toll_text_has_fitted_excel_columns_and_rows(self):
        self.login()
        movement = Movement.objects.filter(vehicle=self.kangoo, is_toll=True).first()
        movement.toll_load = "Carga de materiales para obra con detalle de bobinas y bolsas de arena " * 3
        movement.save(update_fields=["toll_load"])
        response = self.client.get(
            f"/peajes/exportar-pdf/?period=monthly&month=3&year=2026&vehiculo={self.kangoo.pk}&format=xlsx"
        )
        with zipfile.ZipFile(BytesIO(response.content)) as workbook:
            sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
            styles = ElementTree.fromstring(workbook.read("xl/styles.xml"))
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        columns = sheet.findall("s:cols/s:col", ns)
        self.assertEqual(len(columns), 6)
        self.assertGreater(float(columns[5].get("width")), float(columns[0].get("width")))
        self.assertLessEqual(float(columns[5].get("width")), 52)
        wrapped = styles.findall("s:cellXfs/s:xf/s:alignment", ns)
        self.assertTrue(any(alignment.get("wrapText") == "1" for alignment in wrapped))
        data_rows = sheet.findall("s:sheetData/s:row", ns)
        self.assertTrue(any(float(row.get("ht", 0)) > 40 for row in data_rows))
        self.assertTrue(data_rows[-1].findall(".//s:t", ns))
        self.assertIn('FF202020', ElementTree.tostring(styles, encoding="unicode"))

    def test_empty_export_message_spans_the_table(self):
        self.login()
        url = "/peajes/exportar-pdf/?period=monthly&month=3&year=2035"
        with zipfile.ZipFile(BytesIO(self.client.get(f"{url}&format=xlsx").content)) as workbook:
            sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
            definition = workbook.read("xl/workbook.xml").decode("utf-8")
        ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        rows = sheet.findall("s:sheetData/s:row", ns)
        last_row = rows[-1].get("r")
        merges = [cell.get("ref") for cell in sheet.findall("s:mergeCells/s:mergeCell", ns)]
        self.assertIn(f"A{last_row}:F{last_row}", merges)
        self.assertIn("Sin registros para el período seleccionado.", ElementTree.tostring(rows[-1], encoding="unicode"))
        self.assertIn("$1:$9", definition)
        with zipfile.ZipFile(BytesIO(self.client.get(f"{url}&format=docx").content)) as document:
            body = document.read("word/document.xml").decode("utf-8")
        self.assertIn('w:gridSpan w:val="6"', body)

    def test_vehicle_usage_export_keeps_both_sections(self):
        self.login()
        url = "/reportes/vehiculos/exportar-pdf/?period=monthly&month=3&year=2026"
        with zipfile.ZipFile(BytesIO(self.client.get(f"{url}&format=xlsx").content)) as workbook:
            sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("Resumen por vehículo", sheet)
        self.assertIn("Detalle de salidas", sheet)
        self.assertIn("Obra Norte", sheet)
        with zipfile.ZipFile(BytesIO(self.client.get(f"{url}&format=docx").content)) as document:
            body = document.read("word/document.xml").decode("utf-8")
        self.assertIn("Resumen por vehículo", body)
        self.assertIn("Detalle de salidas", body)

    def test_dashboard_reflects_the_vehicle_filter(self):
        self.login()
        response = self.client.get(f"/peajes/?period=monthly&month=3&year=2026&vehiculo={self.hilux.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["month_toll_total"], 2)
        self.assertEqual(response.context["month_toll_vehicle_count"], 1)
        self.assertEqual(
            [(row["destination"], row["total"]) for row in response.context["month_toll_destinations"]],
            [("Obra Norte", 2)],
        )
        self.assertEqual(response.context["month_toll_label"], "Marzo 2026")
        self.assertTrue(all(movement.vehicle == self.hilux for movement in response.context["recent_tolls"]))
        self.assertEqual(response.context["selected_vehicles"], [self.hilux])
        self.assertContains(response, f'name="vehiculo" value="{self.hilux.pk}" checked')
        self.assertContains(response, f"vehiculo={self.hilux.pk}")
        self.assertContains(response, "Filtrado por:")

        several = self.client.get(
            f"/peajes/?period=monthly&month=3&year=2026&vehiculo={self.hilux.pk}&vehiculo={self.kangoo.pk}"
        )
        self.assertEqual(several.context["month_toll_total"], 3)
        self.assertEqual(several.context["month_toll_vehicle_count"], 2)
        self.assertContains(several, "2 vehículos")

    def test_dashboard_groups_destination_variants_under_the_worksite_name(self):
        WorkSite.objects.create(name="Obra Norte")
        Movement.objects.create(
            vehicle=self.kangoo, driver_name="Otro", departure_at=local_moment(2026, 3, 22),
            return_at=local_moment(2026, 3, 22, 18), destination="  obra   NORTE ", is_toll=True,
        )
        self.login()
        response = self.client.get("/peajes/?period=monthly&month=3&year=2026")
        rows = [(row["destination"], row["total"]) for row in response.context["month_toll_destinations"]]
        self.assertEqual(rows, [("Obra Norte", 3), ("Obra Este", 1), ("Obra Sur", 1)])

    def test_dashboard_without_filter_or_with_invalid_values_shows_everything(self):
        self.login()
        for url in [
            "/peajes/?period=monthly&month=3&year=2026",
            "/peajes/?period=monthly&month=3&year=2026&vehiculo=nada&vehiculo=123456789",
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["month_toll_total"], 4)
            self.assertEqual(response.context["selected_vehicles"], [])
            self.assertContains(response, "Todos los vehículos")
            self.assertNotContains(response, "Filtrado por:")

    def test_dashboard_all_months_and_impossible_year_do_not_fail(self):
        self.login()
        yearly = self.client.get(f"/peajes/?period=monthly&month=&year=2026&vehiculo={self.hilux.pk}")
        self.assertEqual(yearly.context["month_toll_total"], 3)
        self.assertEqual(yearly.context["month_toll_label"], "Todos los meses de 2026")
        self.assertEqual(self.client.get("/peajes/?month=3&year=99999").status_code, 200)
        self.assertEqual(self.client.get("/peajes/exportar-pdf/?month=12&year=9999").status_code, 200)


class AccessEntryLongTextTests(LoginMixin, TestCase):
    def test_access_with_200_characters_is_accepted(self):
        self.login("Garita")
        driver = long_text("Juan Carlos de los Santos Rodríguez Peña", 200)
        vehicle = long_text(EXTERNAL_VEHICLE, 200)
        response = self.client.post(
            "/entradas/",
            {"action": "access_entry", "driver_custom": driver, "vehicle_text": vehicle, "notes": ""},
        )
        self.assertEqual(response.status_code, 302)
        entry = AccessEntry.objects.get()
        self.assertEqual(entry.driver_name, driver)
        self.assertEqual(entry.vehicle_text, vehicle.upper())
        self.assertEqual(len(entry.vehicle_text), 200)

    def test_fields_accept_exactly_255_characters(self):
        form = AccessEntryForm(data={"driver_custom": "D" * 255, "vehicle_text": long_text(EXTERNAL_VEHICLE, 255)})
        self.assertTrue(form.is_valid(), form.errors)
        entry = form.save()
        entry.refresh_from_db()
        self.assertEqual(len(entry.driver_name), 255)
        self.assertEqual(len(entry.vehicle_text), 255)

    def test_driver_longer_than_255_gets_a_clear_message_and_not_the_misleading_one(self):
        form = AccessEntryForm(data={"driver_custom": "D" * 300, "vehicle_text": EXTERNAL_VEHICLE})
        self.assertFalse(form.is_valid())
        self.assertNotIn("driver_choice", form.errors)
        message = " ".join(form.errors["driver_custom"])
        self.assertIn("255", message)
        self.assertIn("300", message)
        self.assertNotIn(MISLEADING_DRIVER_ERROR, str(form.errors))

        self.login("Garita")
        response = self.client.post(
            "/entradas/",
            {"action": "access_entry", "driver_custom": "D" * 300, "vehicle_text": EXTERNAL_VEHICLE},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(AccessEntry.objects.count(), 0)
        self.assertContains(response, "Máximo 255 caracteres: escribiste 300.")
        self.assertNotContains(response, MISLEADING_DRIVER_ERROR)

    def test_vehicle_longer_than_255_gets_a_clear_message(self):
        form = AccessEntryForm(data={"driver_custom": "Visita", "vehicle_text": long_text(EXTERNAL_VEHICLE, 256)})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["vehicle_text"], ["Máximo 255 caracteres: escribiste 256. Acortá el texto para guardar."])
        self.assertNotIn("maxlength", str(form["vehicle_text"]))
        self.assertNotIn("maxlength", str(form["driver_custom"]))

    def test_missing_driver_still_asks_for_one(self):
        form = AccessEntryForm(data={"driver_custom": "", "vehicle_text": EXTERNAL_VEHICLE})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["driver_choice"], [MISLEADING_DRIVER_ERROR])

    def test_internal_vehicle_rejection_names_the_matching_vehicle(self):
        vehicle = Vehicle.objects.create(name="Amarok prueba", identifier="ZZ900XY", tracks_mileage=False)
        form = AccessEntryForm(data={"driver_custom": "Visita", "vehicle_text": "Camioneta zz 900 xy de la obra"})
        self.assertFalse(form.is_valid())
        message = form.errors["vehicle_text"][0]
        self.assertIn(vehicle.display_name, message)
        self.assertIn("flota propia", message)
        self.assertIn("ZZ900XY", message)

    def test_edit_form_uses_the_same_limits(self):
        entry = AccessEntry.objects.create(driver_name="Visita", vehicle_text="Siena")
        values = {"entered_at": "2026-03-01T10:00", "exited_at": "", "notes": ""}
        accepted = AccessEntryEditForm(data={**values, "driver_name": "D" * 255, "vehicle_text": "V" * 255}, instance=entry)
        self.assertTrue(accepted.is_valid(), accepted.errors)
        rejected = AccessEntryEditForm(data={**values, "driver_name": "D" * 256, "vehicle_text": "Siena"}, instance=entry)
        self.assertFalse(rejected.is_valid())
        self.assertIn("escribiste 256", rejected.errors["driver_name"][0])

    def test_tables_clip_long_texts_and_keep_the_full_value_in_title(self):
        vehicle = long_text(EXTERNAL_VEHICLE, 250)
        AccessEntry.objects.create(driver_name="Visita", vehicle_text=vehicle)
        self.login()
        for url in ["/entradas/", "/accesos/"]:
            response = self.client.get(url)
            self.assertContains(response, f'class="text-clip wide" title="{vehicle}"')


class WorkSiteTollRuleTests(LoginMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.hilux = Vehicle.objects.create(name="Hilux prueba", identifier="ZZ100AA", tracks_mileage=False)
        cls.kangoo = Vehicle.objects.create(name="Kangoo prueba", identifier="ZZ200BB", tracks_mileage=False)
        cls.inactive = Vehicle.objects.create(name="Viejo prueba", identifier="ZZ300CC", tracks_mileage=False, active=False)

    def departure(self, vehicle, destination, toll_load="Carga de prueba"):
        return self.client.post(
            "/salidas/nueva/",
            {"vehicle": vehicle.pk, "driver_custom": "Chofer de prueba", "destination_custom": destination, "toll_load": toll_load},
            follow=True,
        )

    def test_worksite_create_and_edit_save_the_toll_vehicles(self):
        self.login()
        response = self.client.get("/obras/nueva/")
        self.assertContains(response, "Patentes que pagan peaje en esta obra")
        self.assertContains(response, self.hilux.display_name)
        self.assertNotContains(response, self.inactive.display_name)

        response = self.client.post(
            "/obras/nueva/",
            {"name": "Obra Canning", "active": "on", "toll_vehicles": [self.hilux.pk, self.kangoo.pk]},
        )
        self.assertEqual(response.status_code, 302)
        worksite = WorkSite.objects.get(name="Obra Canning")
        self.assertEqual(set(worksite.toll_vehicles.all()), {self.hilux, self.kangoo})

        response = self.client.post(
            f"/obras/{worksite.pk}/editar/",
            {"name": "Obra Canning", "active": "on", "toll_vehicles": [self.kangoo.pk]},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(worksite.toll_vehicles.all()), [self.kangoo])

        listing = self.client.get("/choferes-obras/")
        self.assertContains(listing, "Pagan peaje")
        self.assertContains(listing, "1 patente</span>")

    def test_editing_keeps_an_inactive_vehicle_that_was_already_marked(self):
        worksite = WorkSite.objects.create(name="Obra Vieja")
        worksite.toll_vehicles.add(self.inactive)
        self.login()
        response = self.client.get(f"/obras/{worksite.pk}/editar/")
        self.assertContains(response, f"{self.inactive.display_name} (inactivo)")
        self.client.post(
            f"/obras/{worksite.pk}/editar/",
            {"name": "Obra Vieja", "active": "on", "toll_vehicles": [self.inactive.pk, self.hilux.pk]},
        )
        self.assertEqual(set(worksite.toll_vehicles.all()), {self.inactive, self.hilux})

    def test_departure_to_a_toll_worksite_is_marked_automatically(self):
        worksite = WorkSite.objects.create(name="Obra Canning")
        worksite.toll_vehicles.add(self.hilux)
        self.login()
        response = self.departure(self.hilux, "  obra   CANNING ")
        movement = Movement.objects.get(vehicle=self.hilux)
        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.toll_load, "Carga de prueba")
        self.assertEqual(movement.destination, "obra   CANNING")
        self.assertContains(response, "Se marcó como peaje porque en la obra Obra Canning esa patente paga peaje.")

    def test_departure_to_a_toll_worksite_requires_the_toll_load(self):
        worksite = WorkSite.objects.create(name="Obra Canning")
        worksite.toll_vehicles.add(self.hilux)
        self.login()
        response = self.departure(self.hilux, "Obra Canning", toll_load="")
        self.assertFalse(Movement.objects.exists())
        self.assertContains(response, "Completá la carga del peaje para registrar esta salida.")
        self.assertContains(response, 'id="toll-load-dialog"')

    def test_match_ignores_case_with_accents(self):
        worksite = WorkSite.objects.create(name="Barrio Los Álamos")
        worksite.toll_vehicles.add(self.kangoo)
        form = DepartureForm(data={"vehicle": self.kangoo.pk, "driver_custom": "Chofer", "destination_custom": "BARRIO LOS ÁLAMOS", "toll_load": "Bobinas"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.toll_worksite, worksite)
        movement = form.save()
        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.toll_load, "Bobinas")

    def test_hidden_worksite_choice_also_applies_the_rule(self):
        worksite = WorkSite.objects.create(name="Obra Canning")
        worksite.toll_vehicles.add(self.hilux)
        form = DepartureForm(data={"vehicle": self.hilux.pk, "driver_custom": "Chofer", "worksite_choice": worksite.pk, "toll_load": "Caños"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().is_toll)

    def test_without_a_rule_the_departure_is_not_marked(self):
        worksite = WorkSite.objects.create(name="Obra Canning")
        worksite.toll_vehicles.add(self.hilux)
        self.login()
        response = self.departure(self.kangoo, "Obra Canning")
        self.assertFalse(Movement.objects.get(vehicle=self.kangoo).is_toll)
        self.assertNotContains(response, "Se marcó como peaje")
        self.departure(self.hilux, "Obra Canning Norte")
        self.assertFalse(Movement.objects.get(vehicle=self.hilux).is_toll)

    def test_rules_do_not_change_existing_movements(self):
        previous = Movement.objects.create(
            vehicle=self.hilux, driver_name="Chofer", departure_at=local_moment(2026, 3, 1),
            return_at=local_moment(2026, 3, 1, 18), destination="Obra Canning",
        )
        self.login()
        self.client.post("/obras/nueva/", {"name": "Obra Canning", "active": "on", "toll_vehicles": [self.hilux.pk]})
        previous.refresh_from_db()
        self.assertFalse(previous.is_toll)

    def test_departure_form_receives_the_rules_for_the_live_notice(self):
        worksite = WorkSite.objects.create(name="Obra Canning")
        worksite.toll_vehicles.add(self.hilux, self.kangoo)
        self.login()
        response = self.client.get("/salidas/nueva/")
        self.assertEqual(response.context["toll_rules"], {str(self.hilux.pk): ["Obra Canning"], str(self.kangoo.pk): ["Obra Canning"]})
        self.assertContains(response, 'id="toll-rules-data"')
        self.assertContains(response, 'id="toll-rule-notice"')
        self.assertContains(response, 'id="toll-load-dialog"')
        self.assertContains(response, 'id="id_toll_load"')

class MovementChipsTests(LoginMixin, TestCase):
    def setUp(self):
        import json
        self.json = json.dumps
        self.vehicle = Vehicle.objects.create(name="Vehículo chips", identifier="CHIP-01", tracks_mileage=False)
        self.north = WorkSite.objects.create(name="Prueba Norte")
        self.south = WorkSite.objects.create(name="Prueba Sur")
        self.north.toll_vehicles.add(self.vehicle)
        self.south.toll_vehicles.add(self.vehicle)

    def departure(self, **changes):
        data = {"vehicle": self.vehicle.pk, "driver_custom": self.json(["Persona Uno", "Persona Dos"]),
                "destination_custom": self.json(["Prueba Norte", "Prueba Sur"]), "toll_load": "Vacío",
                "remittances": self.json(["R-1", "R-2"])}
        data.update(changes)
        return DepartureForm(data=data)

    def test_remittance_limits_and_invalid_characters(self):
        for values in ([str(n) for n in range(11)], ["R 1"], ["R,1"], ["R\t1"], ["R\n1"], ["R" * 81]):
            with self.subTest(values=values):
                form = self.departure(remittances=self.json(values))
                self.assertFalse(form.is_valid())
                self.assertIn("remittances", form.errors)
        form = self.departure(remittances=self.json([str(n) for n in range(10)]))
        self.assertTrue(form.is_valid(), form.errors)

    def test_multiple_destinations_count_one_toll_and_preserve_names(self):
        form = self.departure(destination_custom=self.json([" prueba   NORTE ", "Prueba Sur"]))
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        self.assertTrue(movement.is_toll)
        self.assertEqual(movement.driver_name, "Persona Uno\nPersona Dos")
        self.assertEqual(movement.remittances.count(), 2)
        start, end = month_period(timezone.localdate().year, timezone.localdate().month)
        rows = toll_pdf_rows(start, end, [self.vehicle])
        self.assertEqual(len(rows), 1)
        from .reports import period_report
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as queries:
            period_report(start, end)
        self.assertLessEqual(len(queries), 3)

    def test_load_required_and_removed_when_no_toll_destinations(self):
        form = self.departure(toll_load="")
        self.assertFalse(form.is_valid())
        self.assertIn("toll_load", form.errors)
        form = self.departure(destination_custom=self.json(["Destino libre"]))
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        self.assertFalse(movement.is_toll)
        self.assertEqual(movement.toll_load, "")

    def test_legacy_remittances_can_be_preserved_in_edit(self):
        from .forms import MovementTollForm
        from .models import MovementRemittance
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Chofer anterior", destination="Destino anterior")
        MovementRemittance.objects.create(movement=movement, number="ANTIGUO, CON ESPACIOS")
        form = MovementTollForm(movement, data={"remittances": self.json(["ANTIGUO, CON ESPACIOS"]), "toll_load": ""})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(movement.remittances.get().number, "ANTIGUO, CON ESPACIOS")
        form = MovementTollForm(movement, data={"remittances": self.json(["Nuevo, inválido"])})
        self.assertFalse(form.is_valid())

    def test_history_search_and_all_export_formats_share_filtered_rows(self):
        from django.urls import reverse
        from .models import MovementRemittance
        self.login()
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Persona Uno\nPersona Dos", destination="Prueba Norte\nPrueba Sur")
        MovementRemittance.objects.create(movement=movement, number="CHIP-123")
        MovementRemittance.objects.create(movement=movement, number="CHIP-124")
        other = Vehicle.objects.create(name="No incluido", identifier="CHIP-02", tracks_mileage=False)
        Movement.objects.create(vehicle=other, driver_name="Otra persona")
        url = reverse("full_history")
        response = self.client.get(url, {"remittance": "CHIP-12", "driver": "Persona Dos", "worksite": "Prueba Sur"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
        for fmt in ["xlsx", "pdf", "docx", "print"]:
            with patch("flota.views.export_table_response", return_value=HttpResponse("ok")) as export:
                response = self.client.get(reverse("full_history_export"), {"remittance": "CHIP-12", "format": fmt})
                self.assertEqual(response.status_code, 200)
                rows = export.call_args.args[4]
                self.assertEqual(len(rows), 1)
                self.assertIn("CHIP-123", rows[0][4])
            response = self.client.get(reverse("full_history_export"), {"remittance": "CHIP-12", "format": fmt})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(url, {"remittance": "bad code"}).status_code, 400)

    def test_edit_recomputes_toll_and_toll_form_validates_load(self):
        from .forms import MovementEditForm, MovementTollForm, local_datetime_value
        form = self.departure()
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        toll = MovementTollForm(movement, data={"is_toll": "on", "toll_load": ""})
        self.assertFalse(toll.is_valid())
        edit = MovementEditForm(movement, data={"vehicle": self.vehicle.pk, "driver_name": self.json(["Uno", "Dos"]),
            "destination": self.json(["Libre"]), "departure_at": local_datetime_value(movement.departure_at),
            "remittances": self.json(["R-1"]), "is_toll": "on", "toll_load": "Vacío"})
        self.assertTrue(edit.is_valid(), edit.errors)
        edit.save()
        movement.refresh_from_db()
        self.assertFalse(movement.is_toll)
        self.assertEqual(movement.toll_load, "")

    def test_historical_single_remittance_with_newline_is_not_split(self):
        from .forms import MovementTollForm
        from .models import MovementRemittance
        movement = Movement.objects.create(vehicle=self.vehicle, driver_name="Anterior", destination="Libre")
        legacy = "R-ANTIGUO\nCON NOTA"
        MovementRemittance.objects.bulk_create([MovementRemittance(movement=movement, number=legacy)])
        initial = MovementTollForm(movement).initial["remittances"]
        form = MovementTollForm(movement, data={"remittances": initial})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(movement.remittances.get().number, legacy)
