from django.urls import path, include
from . import views
urlpatterns = [
    path('api/health', views.health, name='cloud_health'),
    path('api/auth/csrf', views.csrf, name='cloud_csrf'),
    path('api/auth/login', views.login, name='cloud_login'),
    path('api/auth/session', views.session, name='cloud_session'),
    path('api/auth/logout', views.logout, name='cloud_logout'),
    path('ingresar/', views.login, name='cloud_login'),
    path('salir/', views.logout, name='cloud_logout'),
    path('api/auth/google/start', views.google_start, name='cloud_google_start'),
    path('api/auth/google/callback', views.google_callback, name='cloud_google_callback'),
    path('api/admin/users', views.user_write, name='cloud_user_write'),
    path('api/admin/users/<int:pk>', views.user_write, name='cloud_user_write'),
    path('usuarios/', views.user_form, name='cloud_user_new'),
    path('cloud/usuarios/nuevo/', views.user_form, name='cloud_user_new'),
    path('cloud/usuarios/<int:pk>/', views.user_form, name='cloud_user_form'),
    path('excel/<int:pk>/', views.spreadsheet_detail, name='cloud_spreadsheet_detail'),
    path('', include('flota.urls')),
]
