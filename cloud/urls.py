from django.urls import path, include
from . import views
from . import backup_views
from . import devices
urlpatterns = [
    path('manifest.json', views.manifest, name='manifest'),
    path('configuracion/exportar-base/', backup_views.backup_page, name='database_export'),
    path('configuracion/importar-base/', backup_views.backup_page, name='database_import'),
    path('configuracion/restaurar-respaldo/', backup_views.backup_page, name='database_restore'),
    path('configuracion/descargar-ultimo-backup/', backup_views.download, name='database_download'),
    path('api/health', views.health, name='cloud_health'),
    path('api/auth/csrf', views.csrf, name='cloud_csrf'),
    path('api/auth/login', views.login, name='cloud_login'),
    path('api/auth/session', views.session, name='cloud_session'),
    path('api/auth/logout', views.logout, name='cloud_logout'),
    path('ingresar/', views.login, name='cloud_login'),
    path('salir/', views.logout, name='cloud_logout'),
    path('api/auth/google/start', views.google_start, name='cloud_google_start'),
    path('api/auth/google/callback', views.google_callback, name='cloud_google_callback'),
    path('oauth/google/iniciar/', views.google_start, name='cloud_google_recovery'),
    path('oauth/google/confirmar/', views.google_handoff_confirm, name='cloud_google_handoff_confirm'),
    path('api/auth/google/estado', views.google_status, name='cloud_google_status'),
    path('api/admin/users', views.user_write, name='cloud_user_write'),
    path('api/admin/users/<int:pk>', views.user_write, name='cloud_user_write'),
    path('cloud/usuarios/nuevo/', views.user_form, name='cloud_user_new'),
    path('cloud/usuarios/<int:pk>/equipos/', devices.save_trusted_devices, name='cloud_devices_save'),
    path('ingresar/equipo/', devices.device_login, name='cloud_device_login'),
    path('cloud/usuarios/<int:pk>/', views.user_form, name='cloud_user_form'),
    path('excel/<int:pk>/', views.spreadsheet_detail, name='cloud_spreadsheet_detail'),
    path('', include('flota.urls')),
]
