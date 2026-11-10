from .access import current_app_user
from .permissions import allowed
from django.conf import settings


def user_permissions(request):
    user = current_app_user(request)
    flags = {}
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
