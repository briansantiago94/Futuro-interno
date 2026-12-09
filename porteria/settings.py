"""
Django settings for porteria project.
"""

import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "si"}


def env_list(name, default):
    value = os.environ.get(name)
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


# Apagado salvo que se pida explícitamente (DJANGO_DEBUG=1) para desarrollo local.
DEBUG = env_bool("DJANGO_DEBUG", False)
RUNNING_TESTS = len(sys.argv) > 1 and sys.argv[1] == "test"
SHARED_DATA = env_bool("FUTURO_SHARED_DATA", False)
STRICT_EXTERNAL_REFRESH = env_bool("FUTURO_STRICT_EXTERNAL_REFRESH", True)
DESKTOP_POLICY = env_bool("FUTURO_BACKUP_POLICY", False)
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_FILES = 5
MAX_REQUEST_BYTES = 25 * 1024 * 1024

# La app de escritorio genera y pasa una clave propia por instalación.
# La clave fija sólo sirve para desarrollo y pruebas locales.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not (DEBUG or RUNNING_TESTS):
        raise ImproperlyConfigured(
            "Falta DJANGO_SECRET_KEY. Para desarrollo local definí DJANGO_DEBUG=1; "
            "la app de escritorio genera y pasa su propia clave.")
    SECRET_KEY = "django-insecure-solo-desarrollo-local"

# app.local es el host interno de la app de escritorio: no se resuelve ni se publica.
ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS",
    ["127.0.0.1", "localhost", "testserver", "app.local"],
)

CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", [])

LOGIN_FAILURE_LIMIT = int(os.environ.get("DJANGO_LOGIN_FAILURE_LIMIT", "5"))
LOGIN_LOCKOUT_MINUTES = int(os.environ.get("DJANGO_LOGIN_LOCKOUT_MINUTES", "10"))


# Application definition

INSTALLED_APPS = [
    'flota',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'flota.middleware.SecurityHeadersMiddleware',
    'flota.middleware.SharedRevisionMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'flota.middleware.DatabaseSafetyMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'porteria.urls'

# Los formularios emergentes pertenecen al mismo origen que la pantalla principal.
X_FRAME_OPTIONS = 'SAMEORIGIN'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'flota.permission_context.user_permissions',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'porteria.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.2/ref/settings/#databases

APP_STORAGE_DIR = Path(os.environ.get("FUTURO_DATA_DIR") or (Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "FuturoConstrucciones" if os.name == "nt" and os.environ.get("FUTURO_SHARED_DATA") == "1" else BASE_DIR)).expanduser()
APP_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': APP_STORAGE_DIR / 'futuro_construcciones.db',
        'ATOMIC_REQUESTS': True,
        'OPTIONS': {'timeout': 30, 'transaction_mode': 'IMMEDIATE'},
    }
}
# Sesiones en la base: revocables y sin depender de que nadie lea secret_key.
SESSION_ENGINE = "django.contrib.sessions.backends.db"


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 10},
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'es-ar'

TIME_ZONE = 'America/Argentina/Buenos_Aires'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = '/media/'
MEDIA_ROOT = APP_STORAGE_DIR / 'media'

# Sin scripts en línea ni orígenes externos. Los estilos en línea quedan permitidos sólo
# para la ventana de impresión, que escribe un documento con su propio <style>.
CSP_IMG_SOURCES = ["'self'", 'data:', 'blob:']
CSP_FORM_ACTIONS = ["'self'"]


def build_content_security_policy(img_sources, form_actions):
    return '; '.join([
        "default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'",
        'img-src ' + ' '.join(img_sources), "font-src 'self' data:", "connect-src 'self'",
        "object-src 'none'", "base-uri 'self'", 'form-action ' + ' '.join(form_actions),
        "frame-ancestors 'self'",
    ])


CONTENT_SECURITY_POLICY = build_content_security_policy(CSP_IMG_SOURCES, CSP_FORM_ACTIONS)
PERMISSIONS_POLICY = 'camera=(), microphone=(), geolocation=(), payment=(), usb=(), serial=(), interest-cohort=()'

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_AGE = int(os.environ.get("DJANGO_SESSION_COOKIE_AGE", "28800"))

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

TEST_RUNNER = 'flota.test_runner.Runner'
