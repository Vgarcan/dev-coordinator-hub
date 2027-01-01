"""Tell a new installation what is still missing. Run ``manage.py check``."""
from django.conf import settings
from django.core.checks import Warning, register

REQUIRED = (
    ('ALLOWED_HOSTS', 'DCH_PUBLIC_URL', 'No public address is set, so every request is rejected.'),
    ('MFA_ENCRYPTION_KEY', 'MFA_ENCRYPTION_KEY', 'Authenticator secrets cannot be encrypted. Sign-in stays closed.'),
    ('TURNSTILE_SITE_KEY', 'TURNSTILE_SITE_KEY', 'Turnstile is not configured. Sign-in stays closed.'),
    ('TURNSTILE_SECRET_KEY', 'TURNSTILE_SECRET_KEY', 'Turnstile is not configured. Sign-in stays closed.'),
)


@register()
def installation(app_configs, **kwargs):
    return [Warning(message, hint=f'Set {variable} in backend/.env. See docs/CONFIGURATION.md.',
                    id=f'dch.W{number:03}')
            for number, (name, variable, message) in enumerate(REQUIRED, 1)
            if not getattr(settings, name)]
