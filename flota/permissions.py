"""Permisos explícitos por acción. None conserva el comportamiento histórico del rol."""
from django.conf import settings
GROUPS = {
    'departures': 'Salidas', 'returns': 'Entradas', 'accesses': 'Accesos externos',
    'concrete': 'Hormigón', 'suppliers': 'Movimientos de proveedores', 'tolls': 'Peajes',
    'vehicles': 'Vehículos', 'catalogs': 'Choferes, obras y proveedores habituales',
}
CHOICES = []
for group, label in GROUPS.items():
    for action, verb in [('view', 'Ver'), ('create', 'Crear'), ('edit', 'Editar'), ('delete', 'Eliminar')]:
        CHOICES.append((f'{group}.{action}', f'{label} · {verb}'))
    if group in ('returns', 'accesses', 'concrete', 'suppliers'):
        CHOICES.append((f'{group}.close', f'{label} · Registrar cierre'))
CHOICES += [
    ('vehicles.activate', 'Vehículos · Activar / desactivar'),
    ('catalogs.activate', 'Catálogos · Activar / desactivar'),
    ('departures.restore', 'Salidas · Restaurar borrados'),
    ('departures.purge', 'Salidas · Eliminar definitivamente'),
    ('attendance.view', 'Asistencia · Consultar'),
    ('attendance.manage', 'Asistencia · Administrar personal, grupos e importaciones'),
    ('files.view', 'Archivos · Consultar'), ('files.import', 'Archivos · Importar'),
    ('files.edit', 'Archivos · Editar'), ('files.delete', 'Archivos · Eliminar'),
    ('reports.view', 'Reportes · Consultar'), ('data.export', 'Datos · Exportar PDF y archivos'),
    ('backup.export', 'Respaldos · Exportar'), ('backup.restore', 'Respaldos · Importar y restaurar'),
    ('users.manage', 'Seguridad · Administrar usuarios y permisos'),
    ('audit.view', 'Seguridad · Ver auditoría y notificaciones'),
    ('profile.photo', 'Mi cuenta · Cambiar foto'), ('profile.password', 'Mi cuenta · Cambiar contraseña'),
]
KEYS = {key for key, _ in CHOICES}
ROUTES = {}

def bind(names, *permissions):
    for name in names.split():
        ROUTES[name] = permissions

bind('vehicle_list', 'vehicles.view')
bind('vehicle_create', 'vehicles.create')
bind('vehicle_edit vehicle_cycle_mileage_mode vehicle_adjust_km', 'vehicles.edit')
bind('vehicle_delete', 'vehicles.delete')
bind('vehicle_toggle_active', 'vehicles.activate')
bind('catalog_list supplier_catalog', 'catalogs.view')
bind('driver_create worksite_create supplier_create_catalog', 'catalogs.create')
bind('driver_edit worksite_edit supplier_edit_catalog', 'catalogs.edit')
bind('driver_delete worksite_delete supplier_delete_catalog', 'catalogs.delete')
bind('driver_toggle_active worksite_toggle_active supplier_toggle_active', 'catalogs.activate')
for prefix, group in [('concrete', 'concrete'), ('supplier', 'suppliers')]:
    bind(f'{prefix}_dashboard {prefix}_history', f'{group}.view')
    for action in ('create', 'edit', 'delete', 'close'):
        bind(f'{prefix}_{action}', f'{group}.{action}')
bind('access_history', 'accesses.view')
bind('access_edit', 'accesses.edit')
bind('access_delete', 'accesses.delete')
bind('access_close', 'accesses.close')
bind('index history full_history', 'departures.view', 'accesses.view')
bind('departure_create', 'departures.create')
bind('entry_list', 'returns.view')
bind('entry_close', 'returns.close')
bind('movement_edit', 'departures.edit')
bind('movement_delete', 'departures.delete')
bind('toll_dashboard toll_movement_history trash_dashboard', 'tolls.view')
bind('toll_mark', 'tolls.create')
# Portería sin conexión: cada envío se vuelve a autorizar como salida o entrada.
bind('service_worker offline_shell offline_snapshot offline_submit')
# Notificaciones: cada equipo elige sus avisos y el servidor sólo ofrece los que el usuario puede ver.
bind('push_settings push_device_state push_device_save push_device_delete push_device_test push_cron')
bind('toll_edit', 'tolls.edit')
bind('user_list user_create user_edit user_toggle_password_required', 'users.manage')
bind('password_change', 'profile.password')
bind('user_photo_change', 'profile.photo')
bind('notifications_list notification_detail', 'audit.view')
bind('notification_restore_movement', 'audit.view', 'departures.restore')
bind('notification_purge_movement', 'audit.view', 'departures.purge')
bind('attendance_dashboard attendance_live attendance_review attendance_import_list attendance_import_detail staff_list staff_detail staff_group_list staff_group_detail', 'attendance.view')
bind('attendance_upload attendance_punch_correct attendance_punch_delete attendance_import_edit attendance_import_delete staff_create staff_edit staff_group_create staff_group_edit staff_group_toggle_active staff_toggle_active staff_upload', 'attendance.manage')
# Inventory policy only: the machine endpoint always requires its own bearer,
# even when a logged-in operator has attendance.manage.
bind('recibir_fichadas', 'attendance.manage')
bind('reports_dashboard current_month_report monthly_report yearly_report vehicle_report', 'reports.view', 'departures.view', 'attendance.view')
bind('access_monthly_report access_yearly_report', 'reports.view', 'accesses.view')
for name, group in [('concrete', 'concrete'), ('supplier', 'suppliers'), ('toll', 'tolls'), ('vehicle_usage', 'departures'), ('attendance', 'attendance')]:
    bind(f'{name}_pdf_export', f'{group}.view', 'data.export')
bind('spreadsheet_list spreadsheet_detail', 'files.view')
bind('spreadsheet_upload spreadsheet_import_history spreadsheet_review_candidates', 'files.import')
bind('spreadsheet_edit', 'files.edit')
bind('spreadsheet_delete', 'files.delete')
bind('spreadsheet_download', 'files.view', 'data.export')
bind('database_export', 'backup.export')
bind('database_import database_restore', 'backup.restore')

def allowed(user, name, method='GET'):
    if getattr(settings, 'CLOUD_MODE', False) and name in {'database_export', 'database_import', 'database_restore', 'database_download'}:
        return is_emergency_restore_internal_user(user)
    if user.permissions is None:
        return None
    if name == 'logout_view':
        return True
    required = ROUTES.get(name)
    if required is None:
        return False
    if method not in ('GET', 'HEAD', 'OPTIONS'):
        if name == 'entry_list':
            required = (*required, 'accesses.create')
        elif name == 'database_export':
            # Esta vista también contiene acciones de limpieza de datos.
            required = (*required, 'backup.restore')
        elif name in ('attendance_dashboard', 'staff_list', 'staff_detail', 'reports_dashboard'):
            required = (*required, 'attendance.manage')
    return all(key in user.permissions for key in required)


def is_emergency_restore_internal_user(user):
    return bool(user and user.active and getattr(user, 'is_owner', False) and
                (user.can_manage_all or (user.permissions is not None and 'users.manage' in user.permissions)))
