"""Perfil exclusivo de Vercel: nunca persiste datos de negocio en disco local."""
import os
import tempfile
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from django.core.exceptions import ImproperlyConfigured

os.environ['DJANGO_DEBUG'] = '0'
os.environ['FUTURO_DATA_DIR'] = os.path.join(tempfile.gettempdir(), 'futuro-web-scratch')
os.environ['FUTURO_SHARED_DATA'] = '0'
os.environ['FUTURO_BACKUP_POLICY'] = '0'
from .settings import *  # noqa: E402,F403
import dj_database_url

CLOUD_MODE = True
DEBUG = False
if len(SECRET_KEY) < 32:
    raise ImproperlyConfigured('DJANGO_SECRET_KEY debe tener al menos 32 caracteres.')
url = os.environ.get('DATABASE_URL') or os.environ.get('POSTGRES_URL', '')
# Metadatos del pooler/Prisma no son parámetros de libpq.
parsed_url = urlsplit(url)
query = [(key, value) for key, value in parse_qsl(parsed_url.query)
         if key not in {'supa', 'pgbouncer', 'connection_limit', 'pool_timeout'}]
url = urlunsplit(parsed_url._replace(query=urlencode(query)))
if not url.startswith(('postgres://', 'postgresql://')):
    raise ImproperlyConfigured('DATABASE_URL debe apuntar a PostgreSQL remoto; no se permite SQLite.')
DATABASES = {'default': dj_database_url.parse(url, conn_max_age=0, ssl_require=True)}
DATABASES['default'].update(ATOMIC_REQUESTS=True, DISABLE_SERVER_SIDE_CURSORS=True)
DATABASES['default']['OPTIONS'].update(connect_timeout=10, prepare_threshold=None)
INSTALLED_APPS += ['cloud', 'corsheaders']
MIDDLEWARE = [m for m in MIDDLEWARE if m not in (
    'flota.middleware.SharedRevisionMiddleware', 'flota.middleware.DatabaseSafetyMiddleware')]
MIDDLEWARE.insert(1, 'corsheaders.middleware.CorsMiddleware')
MIDDLEWARE.append('cloud.middleware.CloudGuard')
ROOT_URLCONF = 'cloud.urls'
WSGI_APPLICATION = 'porteria.wsgi_cloud.application'
SESSION_ENGINE = 'django.contrib.sessions.backends.db'
SESSION_COOKIE_NAME = '__Host-futuro_session'
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_SAVE_EVERY_REQUEST = False
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', ['futurointerno.app', 'futurogaritapersonal.vercel.app'])
CSRF_TRUSTED_ORIGINS = env_list('DJANGO_CSRF_TRUSTED_ORIGINS', [
    'https://futurointerno.app', 'https://futurogaritapersonal.vercel.app'])
CORS_ALLOWED_ORIGINS = env_list('CORS_ALLOWED_ORIGINS', [])
CORS_ALLOW_CREDENTIALS = True
APP_ORIGIN = os.environ.get('APP_ORIGIN', 'https://futurointerno.app').rstrip('/')
if APP_ORIGIN not in CSRF_TRUSTED_ORIGINS or not APP_ORIGIN.startswith('https://'):
    raise ImproperlyConfigured('APP_ORIGIN debe ser HTTPS y estar en DJANGO_CSRF_TRUSTED_ORIGINS.')
GOOGLE_ADMIN_EMAIL = os.environ.get('GOOGLE_ADMIN_EMAIL', '').strip().lower()
GOOGLE_ADMIN_SUB = os.environ.get('GOOGLE_ADMIN_SUB', '')
GOOGLE_CLIENT_ID = os.environ.get('GOOGLE_CLIENT_ID', '')
GOOGLE_CLIENT_SECRET = os.environ.get('GOOGLE_CLIENT_SECRET', '')
MAX_UPLOAD_BYTES = 3 * 1024 * 1024
MAX_REQUEST_BYTES = 4 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_REQUEST_BYTES
MEDIA_CONFIGURED = all(os.environ.get(k) for k in (
    'S3_ENDPOINT_URL', 'S3_REGION', 'S3_BUCKET_NAME', 'S3_ACCESS_KEY_ID', 'S3_SECRET_ACCESS_KEY'))
STORAGES = {'default': {'BACKEND': 'cloud.storage.UnconfiguredMediaStorage'},
            'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}
if MEDIA_CONFIGURED:
    STORAGES['default'] = {'BACKEND': 'storages.backends.s3.S3Storage', 'OPTIONS': {
        'endpoint_url': os.environ['S3_ENDPOINT_URL'], 'region_name': os.environ['S3_REGION'],
        'bucket_name': os.environ['S3_BUCKET_NAME'], 'access_key': os.environ['S3_ACCESS_KEY_ID'],
        'secret_key': os.environ['S3_SECRET_ACCESS_KEY'], 'default_acl': None,
        'file_overwrite': False, 'querystring_auth': True, 'querystring_expire': 300,
        'signature_version': 's3v4'}}
