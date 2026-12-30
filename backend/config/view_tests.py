"""Exercise individual view contracts behind the gate tested in test_access."""
from django.conf import settings
from django.test import override_settings


def isolated_views(cls):
    middleware = [item for item in settings.MIDDLEWARE if item != 'config.access.AdminGate']
    return override_settings(MIDDLEWARE=middleware, SECURE_SSL_REDIRECT=False,
                             SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)(cls)


def demo_workspace(cls):
    """Scope sample records to the tests that exercise the static examples."""
    from unittest.mock import patch
    from dashboard import catalogue

    data = catalogue.CATALOGUE
    projects = {row['id']: row['name'] for row in data['projects']}
    stories = {row['id']: row for row in data['stories']}
    cls = patch.dict(catalogue.DATA, data)(cls)
    cls = patch.dict(catalogue.PROJECTS, projects)(cls)
    cls = patch.dict(catalogue.STORIES, stories)(cls)
    return override_settings(DEMO_WORKSPACE=True)(cls)
