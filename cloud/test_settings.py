import tempfile
import os
os.environ['FUTURO_DATA_DIR'] = tempfile.mkdtemp(prefix='futuro-cloud-tests-')
from porteria.settings import *
CLOUD_MODE = True
INSTALLED_APPS += ['cloud']
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:', 'ATOMIC_REQUESTS': True}}
ROOT_URLCONF = 'cloud.urls'
MIDDLEWARE = [m for m in MIDDLEWARE if m not in ('flota.middleware.SharedRevisionMiddleware', 'flota.middleware.DatabaseSafetyMiddleware')]
MIDDLEWARE.append('cloud.middleware.CloudGuard')
SESSION_ENGINE = 'django.contrib.sessions.backends.db'
GOOGLE_ADMIN_EMAIL = 'owner@example.com'
GOOGLE_CLIENT_ID = 'test-client'
GOOGLE_CLIENT_SECRET = 'test-secret'
GOOGLE_ADMIN_SUB = 'owner-sub'
APP_ORIGIN = 'https://testserver'
MEDIA_CONFIGURED = False
MAX_UPLOAD_BYTES = 3 * 1024 * 1024
MAX_BACKUP_UPLOAD_BYTES = 4 * 1024 * 1024
STORAGES = {'default': {'BACKEND': 'cloud.storage.UnconfiguredMediaStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}
PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher']

if os.environ.get('DATABASE_TEST_URL'):
    import dj_database_url
    DATABASES = {'default': dj_database_url.parse(os.environ['DATABASE_TEST_URL'], conn_max_age=0)}
    DATABASES['default']['ATOMIC_REQUESTS'] = True
