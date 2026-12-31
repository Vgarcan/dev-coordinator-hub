"""Exercise individual view contracts behind the gate tested in test_access."""
from django.conf import settings
from django.test import override_settings


def isolated_views(cls):
    middleware = [item for item in settings.MIDDLEWARE if item != 'config.access.AdminGate']
    return override_settings(MIDDLEWARE=middleware, SECURE_SSL_REDIRECT=False,
                             SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)(cls)
