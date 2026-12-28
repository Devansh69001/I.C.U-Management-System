import os
from pathlib import Path
from dotenv import load_dotenv 
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.getenv('DEBUG', 'False') == 'True'
SECRET_KEY = os.getenv('SECRET_KEY', '')
if not SECRET_KEY:
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('SECRET_KEY is missing. Set your own random value in .env.')
ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'corsheaders',
    'drf_yasg',
    'crispy_forms',
    'import_export',
    'django_filters',
    'doctor',
    'nurse',
    'patients',
    'staff',
    'equipment',
    'reports',
    'alerts',
    'vitals',
    'accounts',
    'api',
    'monitoring',
    'records',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'hospital_icu_management.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [os.path.join(BASE_DIR, 'templates')],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'hospital_icu_management.context_processors.critical_alerts',
                'hospital_icu_management.context_processors.asset_version',
            ],
            'builtins': ['records.templatetags.carepulse'],
        },
    },
]

WSGI_APPLICATION = 'hospital_icu_management.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': os.getenv('DATABASE_NAME', 'hospital_icu_db'),
        'USER': os.getenv('DATABASE_USER', 'root'),
        'PASSWORD': os.getenv('DATABASE_PASSWORD', ''),
        'HOST': os.getenv('DATABASE_HOST', 'localhost'),
        'PORT': os.getenv('DATABASE_PORT', '3306'),
        # Automated tests always run against a separate, throw-away database
        # (created and dropped by Django's test runner), never the live one.
        'TEST': {'NAME': os.getenv('DATABASE_TEST_NAME', 'test_hospital_icu_db')},
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
# Timestamps are stored in UTC (USE_TZ) and displayed in the ICU's local time zone.
TIME_ZONE = os.getenv('TIME_ZONE', 'Asia/Kolkata')
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'
STATICFILES_DIRS = [os.path.join(BASE_DIR, 'static')]


MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

# CarePulse medical documents: stored OUTSIDE static/ and MEDIA_ROOT, never served by URL - only
# streamed by an authenticated, role-checked view (records.views.document_file).
CAREPULSE_PRIVATE_MEDIA_ROOT = os.getenv('CAREPULSE_PRIVATE_MEDIA_ROOT', str(BASE_DIR.parent / 'private_media'))
CAREPULSE_MAX_UPLOAD_MB = int(os.getenv('CAREPULSE_MAX_UPLOAD_MB', '10'))
# Local OCR via the engine built into Windows (Windows.Media.Ocr); falls back to manual entry
# when unavailable. Set to 0 to disable.
CAREPULSE_OCR_ENABLED = os.getenv('CAREPULSE_OCR_ENABLED', '1') == '1'
FILE_UPLOAD_MAX_MEMORY_SIZE = 2_621_440
DATA_UPLOAD_MAX_MEMORY_SIZE = 2_621_440
# Alert-response demonstration targets in minutes (configurable; NOT clinical standards).
CAREPULSE_ALERT_TARGETS = {
    'critical': {'acknowledge': 5, 'resolve': 60},
    'warning': {'acknowledge': 15, 'resolve': 240},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# REST Framework Configuration
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
        'rest_framework.authentication.SessionAuthentication',
    ],
    # Patient data must never be readable or writable anonymously.
    'DEFAULT_PERMISSION_CLASSES': [
        'accounts.permissions.RoleApiPermission',
    ],
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10,
}

# CORS Configuration
CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = '/'

# ---------------------------------------------------------------------------
# ICU early-warning engine (monitoring app)
# DEMONSTRATION THRESHOLDS ONLY - not clinically validated. Any key below can be
# overridden here; see monitoring/engine.py (DEFAULT_CONFIG) for the full set
# and deliverables/docs/MONITORING_ENGINE.md for the rationale.
# ---------------------------------------------------------------------------
# Optional: number of staffed ICU beds. When unset, occupancy % / free beds are reported as
# "not configured" instead of being estimated.
ICU_BED_CAPACITY = os.getenv('ICU_BED_CAPACITY') or None

ICU_MONITORING = {
    # 'STALE_AFTER_MINUTES': 30,
}

# Map Django "error" messages to the Bootstrap "danger" alert style.
from django.contrib.messages import constants as message_constants  # noqa: E402
MESSAGE_TAGS = {message_constants.ERROR: "danger"}

# Safety net for automated tests: never write test documents or demo passwords into the real
# private storage / credentials file, and keep tests independent of the host's OCR engine.
import sys as _sys  # noqa: E402
if len(_sys.argv) > 1 and _sys.argv[1] == 'test':
    import tempfile as _tempfile  # noqa: E402
    CAREPULSE_PRIVATE_MEDIA_ROOT = _tempfile.mkdtemp(prefix='carepulse-test-media-')
    ICU_DEMO_CREDENTIALS_FILE = os.path.join(_tempfile.gettempdir(), 'icu_test_demo_credentials.txt')
    CAREPULSE_OCR_ENABLED = False
