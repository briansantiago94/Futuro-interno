"""Prueba 0045 -> 0046 -> 0045 exclusivamente sobre una base temporal."""
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
with tempfile.TemporaryDirectory(prefix='futuro-chips-migration-') as directory:
    os.environ['FUTURO_DATA_DIR'] = directory
    os.environ['DJANGO_SETTINGS_MODULE'] = 'porteria.settings'
    os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
    import django
    django.setup()
    from django.db import connection, connections
    from django.db.migrations.executor import MigrationExecutor
    old = [('flota', '0045_operation_json_response')]
    new = [('flota', '0046_movement_multiple_names')]
    executor = MigrationExecutor(connection)
    executor.migrate(old)
    apps = executor.loader.project_state(old).apps
    vehicle = apps.get_model('flota', 'Vehicle').objects.create(name='Migración prueba', identifier='MIG-CHIPS', tracks_mileage=False)
    movement = apps.get_model('flota', 'Movement').objects.create(vehicle_id=vehicle.pk, driver_name='Chofer, histórico', destination='Obra antigua', notes='Conservar', is_toll=True, toll_load='Vacío')
    apps.get_model('flota', 'MovementRemittance').objects.create(movement_id=movement.pk, number='Remito antiguo con espacios')
    def snapshot(state):
        return (state.get_model('flota','Movement').objects.get(pk=movement.pk).__dict__.copy(),
                list(state.get_model('flota','MovementRemittance').objects.filter(movement_id=movement.pk).values()))
    original, remits = snapshot(apps)
    original.pop('_state')
    for target in (new, old):
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        after, current_remits = snapshot(executor.loader.project_state(target).apps)
        after.pop('_state')
        assert original == after and remits == current_remits
        print(target[0][1] + ': registros y remitos preservados')
    connections.close_all()
