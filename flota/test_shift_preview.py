from django.test import override_settings
from unittest.mock import patch
from .test_strict_shared import StrictSharedTests
from .models import Vehicle
from .services.shared_revision import revision, token
from django.db import connection

@override_settings(STRICT_EXTERNAL_REFRESH=False)
class ShiftPreviewTests(StrictSharedTests):
    # La suite estricta sigue probándose por separado con su configuración original.
    test_stale_submission_is_rejected_before_business_write = None

    def test_previous_turn_revision_does_not_block_save_and_keeps_backup(self):
        vehicle = Vehicle.objects.create(name='Prueba de turnos', active=True)
        old = token(revision(connection))
        Vehicle.objects.filter(pk=vehicle.pk).update(name='Cambio externo')
        with patch('flota.services.backup_policy.queue') as queue:
            response = self.client.post(f'/vehiculos/{vehicle.pk}/activar/', {'_futuro_revision': old})
            self.assertEqual(response.status_code, 302)
            queue.schedule.assert_called_once_with()
        vehicle.refresh_from_db()
        self.assertFalse(vehicle.active)

    def test_quick_departure_preserves_notes_km_and_multiple_values(self):
        page = self.client.get('/salidas/nueva/').content.decode()
        self.assertIn('quick-departure', page)
        self.assertIn('Agregar una observación (opcional)', page)
        self.assertIn('departure-km-field', page)
        self.assertIn('data-chips', page)
        self.assertEqual(page.count('class="ico module-icon"'), 4)

    def test_database_failure_rolls_back_without_queries_in_error_page(self):
        from django.db import DatabaseError, transaction
        from django.test import RequestFactory
        from .middleware import DatabaseSafetyMiddleware
        with transaction.atomic():
            vehicle = Vehicle.objects.create(name='No debe quedar guardado')
            identifier = vehicle.pk
            with self.assertNumQueries(0):
                response = DatabaseSafetyMiddleware(lambda request: None).process_exception(
                    RequestFactory().post('/salidas/nueva/'), DatabaseError('detalle interno secreto'))
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(b'detalle interno secreto', response.content)
        self.assertFalse(Vehicle.objects.filter(pk=identifier).exists())
