import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _split_env_list(name):
    raw_value = os.environ.get(name, '')
    return [item.strip() for item in raw_value.split(',') if item.strip()]


# Production-safe unless DEBUG is explicitly turned on (serve.sh does this).
DEBUG = os.environ.get('DEBUG', '').strip().lower() in {'1', 'true', 'yes', 'on'}

INSECURE_KEY_PREFIX = 'django-insecure-'
SECRET_KEY = os.environ.get('SECRET_KEY', '').strip()
if DEBUG:
    SECRET_KEY = SECRET_KEY or f'{INSECURE_KEY_PREFIX}local-development-only'
elif not SECRET_KEY or SECRET_KEY.startswith(INSECURE_KEY_PREFIX):
    raise ImproperlyConfigured(
        'Set the SECRET_KEY environment variable to a private random value. '
        'For local development, set DEBUG=1 instead (./serve.sh does this).'
    )

ALLOWED_HOSTS = _split_env_list('ALLOWED_HOSTS')
if DEBUG:
    ALLOWED_HOSTS += ['localhost', '127.0.0.1', '[::1]']

CSRF_TRUSTED_ORIGINS = _split_env_list('CSRF_TRUSTED_ORIGINS')

railway_public_domain = os.environ.get('RAILWAY_PUBLIC_DOMAIN')
if railway_public_domain:
    railway_origin = railway_public_domain.strip()
    if not railway_origin.startswith('http://') and not railway_origin.startswith(
        'https://'
    ):
        railway_origin = f'https://{railway_origin}'
    CSRF_TRUSTED_ORIGINS.append(railway_origin)
    # Railway's health checks send this Host header.
    ALLOWED_HOSTS += [
        railway_origin.split('://', 1)[1].rstrip('/'),
        'healthcheck.railway.app',
    ]

CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(CSRF_TRUSTED_ORIGINS))

INSTALLED_APPS = [
    'myapp',
    'members',
    'voting',
    'backups',
    'curation',
    'django.contrib.admin',
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'allauth',
    'allauth.account',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'myproject.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'myapp.context_processors.section',
            ],
        },
    },
]

WSGI_APPLICATION = 'myproject.wsgi.application'

if os.environ.get('PGDATABASE'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('PGDATABASE') or 'postgres',
            'USER': os.environ.get('PGUSER') or 'postgres',
            'PASSWORD': os.environ.get('PGPASSWORD') or '',
            'HOST': os.environ.get('PGHOST') or 'localhost',
            'PORT': os.environ.get('PGPORT') or '5432',
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': os.environ.get('SQLITE_PATH') or BASE_DIR / 'db.sqlite3',
        }
    }

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
if not DEBUG:
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': (
                'whitenoise.storage.CompressedManifestStaticFilesStorage'
            ),
        },
    }

    # The host terminates HTTPS and passes the original scheme in this header.
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r'^health/$']
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # One hour; raise it once the production domain is settled.
    SECURE_HSTS_SECONDS = 3600
    # Subdomain and preload HSTS are deliberately off while the domain is
    # undecided.
    SILENCED_SYSTEM_CHECKS = ['security.W005', 'security.W021']

# Without this, Django does not print error details when DEBUG is off.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': 'WARNING'},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'account_login'
LOGIN_REDIRECT_URL = 'index'
LOGOUT_REDIRECT_URL = 'index'

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]

ACCOUNT_ADAPTER = 'myapp.adapters.MemberAccountAdapter'
ACCOUNT_FORMS = {'reset_password': 'myapp.forms.MemberResetPasswordForm'}
ACCOUNT_EMAIL_VERIFICATION = 'mandatory'
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_LOGIN_METHODS = {'email'}
ACCOUNT_SIGNUP_FIELDS = ['email*', 'password1*', 'password2*']
# A new address replaces the old one once it is confirmed, and the old one is
# told about it.
ACCOUNT_CHANGE_EMAIL = True
ACCOUNT_EMAIL_NOTIFICATIONS = True
ACCOUNT_USER_DISPLAY = 'members.access.display_name'

ACCOUNT_EMAIL_SUBJECT_PREFIX = '[PPG Members Portal] '
# Don't email addresses that have no account: anyone could use the password
# reset form to send mail to strangers and use up the daily sending limit.
ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS = False

# Email is sent through Resend's HTTPS API, because Railway blocks SMTP on its
# Hobby plan. Without an API key, messages are printed to the log instead.
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '').strip()
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL', '').strip()
if RESEND_API_KEY:
    if not DEFAULT_FROM_EMAIL:
        raise ImproperlyConfigured(
            'RESEND_API_KEY is set, so DEFAULT_FROM_EMAIL is required too, '
            'e.g. PPG Members Portal <noreply@ppg.example.org>'
        )
    EMAIL_BACKEND = 'anymail.backends.resend.EmailBackend'
    # Keep the timeout below gunicorn's 30 seconds.
    ANYMAIL = {'RESEND_API_KEY': RESEND_API_KEY, 'REQUESTS_TIMEOUT': 10}
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
    DEFAULT_FROM_EMAIL = DEFAULT_FROM_EMAIL or 'noreply@example.com'
