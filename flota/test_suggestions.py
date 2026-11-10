import json
from datetime import timedelta
from django.test import TestCase
from django.utils import timezone
from .models import AccessEntry, FrequentDriver, Movement, Vehicle, WorkSite
from .forms import DepartureForm
from .services.suggestions import ranked_suggestions


class SuggestionsTests(TestCase):
    def test_frequency_then_recency_and_multiline_values(self):
        vehicle = Vehicle.objects.create(name='Sugerencias', identifier='SUG01')
        now = timezone.now()
        for days in (3, 2, 1):
            Movement.objects.create(vehicle=vehicle, driver_name='Zeta frecuente', destination='Obra Zeta\nObra Secundaria', departure_at=now-timedelta(days=days), return_at=now-timedelta(days=days))
        Movement.objects.create(vehicle=vehicle, driver_name='Beta reciente', destination='Obra Beta', departure_at=now, return_at=now)
        Movement.objects.create(vehicle=vehicle, driver_name='Alfa antigua', destination='Obra Alfa', departure_at=now-timedelta(days=5), return_at=now-timedelta(days=5))
        drivers = ranked_suggestions('driver')
        self.assertLess(drivers.index('Zeta frecuente'), drivers.index('Beta reciente'))
        self.assertLess(drivers.index('Beta reciente'), drivers.index('Alfa antigua'))
        destinations = ranked_suggestions('destination')
        self.assertLess(destinations.index('Obra Zeta'), destinations.index('Obra Beta'))
        self.assertIn('Obra Secundaria', destinations)
        self.assertNotIn('Obra Zeta\nObra Secundaria', destinations)

    def test_external_history_catalog_fallback_and_case_normalization(self):
        FrequentDriver.objects.create(name='Chofer sin uso')
        AccessEntry.objects.create(driver_name='Juan Sugerencia', vehicle_text='ZZ sugerida')
        AccessEntry.objects.create(driver_name='JUAN SUGERENCIA', vehicle_text='ZZ sugerida')
        drivers = ranked_suggestions('driver')
        self.assertEqual(sum(value.casefold()=='juan sugerencia' for value in drivers), 1)
        self.assertLess(next(i for i,v in enumerate(drivers) if v.casefold()=='juan sugerencia'), drivers.index('Chofer sin uso'))
        self.assertIn('ZZ SUGERIDA', ranked_suggestions('vehicle'))

    def test_new_driver_and_destination_remain_valid_and_saved(self):
        vehicle = Vehicle.objects.create(name='Nuevos valores', identifier='SUG02', tracks_mileage=False)
        form = DepartureForm(data={'vehicle': vehicle.pk, 'driver_custom': '["Chofer totalmente nuevo"]', 'destination_custom': '["Destino totalmente nuevo"]', 'remittances': '', 'notes': ''})
        self.assertTrue(form.is_valid(), form.errors)
        movement = form.save()
        self.assertEqual(movement.driver_name, 'Chofer totalmente nuevo')
        self.assertIn('Destino totalmente nuevo', movement.destination)
        suggestions = json.loads(DepartureForm().fields['destination_custom'].widget.attrs['data-suggestions'])
        self.assertIn('Destino totalmente nuevo', suggestions)
