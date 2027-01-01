"""Exercise individual view contracts behind the gate tested in test_access."""
from django.conf import settings
from django.test import override_settings
from runners.models import Job, Relay


def make_job(**values):
    """One piece of work. A question always belongs to a thread, so it gets one of its own."""
    if values.get('kind') == Job.Kind.ASK and 'relay' not in values:
        step = {name: values.get(name, '') for name in ('agent', 'account', 'model', 'effort', 'instructions')}
        values |= {'step': 1, 'relay': Relay.objects.create(project=values['project'], prompt=values.get('prompt', ''), requested_by=values['requested_by'],
                                                            managed=True, max_tokens=100_000, steps=[{**step, 'part': 'direct'}])}
    return Job.objects.create(**values)


def isolated_views(cls):
    middleware = [item for item in settings.MIDDLEWARE if item != 'config.access.AdminGate']
    return override_settings(MIDDLEWARE=middleware, SECURE_SSL_REDIRECT=False,
                             SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)(cls)
