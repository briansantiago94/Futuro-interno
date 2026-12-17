from .access import current_app_user
from .permissions import allowed, is_emergency_restore_internal_user
from django.conf import settings


def suppliers_in_use():
    """Entregas de proveedores solo aparece en el menú cuando hay proveedores o entregas cargadas."""
    from .models import Supplier, SupplierDelivery
    return Supplier.objects.exists() or SupplierDelivery.objects.exists()


def user_permissions(request):
    user = current_app_user(request)
    flags = {
        'cloud_backup_admin': getattr(settings, 'CLOUD_MODE', False) and is_emergency_restore_internal_user(user),
        'suppliers_in_use': suppliers_in_use,
    }
    if getattr(settings, 'CLOUD_MODE', False):
        from cloud.security import has_active_admin_session
        from cloud.devices import current_device
        flags.update(cloud_user_admin=True, google_admin_verified=bool(user and has_active_admin_session(request)),
                     # Número de este equipo, para reconocerlo en la lista de equipos de confianza.
                     device_code=lambda: getattr(current_device(request), 'code', ''))
    if not user or user.permissions is None:
        return {**flags, 'permission_routes': None}
    from .urls import urlpatterns
    routes = []
    for pattern in urlpatterns:
        name = pattern.callback.__name__
        if name == 'login_view':
            continue
        routes.append({
            'pattern': pattern.pattern.regex.pattern,
            'get': allowed(user, name, 'GET') is True,
            'post': allowed(user, name, 'POST') is True,
        })
    return {**flags, 'permission_routes': routes}
