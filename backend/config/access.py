import json
import secrets
from urllib.parse import urlencode
from urllib.request import urlopen

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.forms import LoginForm
from allauth.account.internal.flows.login import get_authentication_records
from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.mfa.models import Authenticator
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.cache import add_never_cache_headers
from django.utils.deprecation import MiddlewareMixin


class NoCache(MiddlewareMixin):
    def process_response(self, request, response):
        add_never_cache_headers(response)
        return response


class ContentPolicy(MiddlewareMixin):
    """Tell the browser what a page may load and run. Text from a model or a project that got past the filters would still do nothing."""
    TURNSTILE = ' https://challenges.cloudflare.com'

    def process_request(self, request):
        request.nonce = secrets.token_urlsafe(16)

    def process_response(self, request, response):
        nonce = f"'nonce-{getattr(request, 'nonce', '')}'"
        check = self.TURNSTILE if request.path.startswith('/accounts/') else ''
        response.headers.setdefault('Content-Security-Policy', '; '.join([
            "default-src 'none'", f"script-src 'self' {nonce}{check}", f"style-src 'self' {nonce} {' '.join(settings.STYLE_SOURCES)}", "style-src-attr 'unsafe-inline'",
            "img-src 'self' data: blob:", "font-src 'self'", f"connect-src 'self'{check}", "manifest-src 'self'", "worker-src 'self'", *([f'frame-src{check}'] if check else []),
            "form-action 'self'", "base-uri 'none'", "frame-ancestors 'none'"]))
        return response


class ClosedAccounts(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return False


class EncryptedMFA(DefaultMFAAdapter):
    def encrypt(self, text):
        return Fernet(settings.MFA_ENCRYPTION_KEY).encrypt(text.encode()).decode()

    def decrypt(self, encrypted_text):
        return Fernet(settings.MFA_ENCRYPTION_KEY).decrypt(encrypted_text.encode()).decode()


def is_admin(user):
    return user.is_active and user.is_staff and user.is_superuser


def verify_turnstile(token):
    if not (settings.MFA_ENCRYPTION_KEY and settings.TURNSTILE_SITE_KEY and settings.TURNSTILE_SECRET_KEY
            and token and len(token) <= 2048):
        return False
    payload = urlencode({'secret': settings.TURNSTILE_SECRET_KEY, 'response': token})
    try:
        with urlopen('https://challenges.cloudflare.com/turnstile/v0/siteverify',
                     data=payload.encode(), timeout=5) as response:
            result = json.load(response)
    except (OSError, ValueError):
        return False
    return (isinstance(result, dict) and result.get('success') is True
            and result.get('action') == 'login'
            and result.get('hostname') in settings.TURNSTILE_HOSTNAMES)


class AdminLogin(LoginForm):
    @property
    def site_key(self):
        if settings.TURNSTILE_SECRET_KEY and settings.MFA_ENCRYPTION_KEY:
            return settings.TURNSTILE_SITE_KEY
        return ""

    def clean(self):
        if not verify_turnstile(self.data.get('cf-turnstile-response')):
            raise ValidationError('Security check failed. Reload and try again.')
        data = super().clean()
        if not self.user or not is_admin(self.user) or not self.user.authenticator_set.filter(
            type=Authenticator.Type.TOTP
        ).exists():
            raise ValidationError('Access denied.')
        return data


class AdminGate(MiddlewareMixin):
    def process_view(self, request, view, args, kwargs):
        route = request.resolver_match.view_name
        if route in {'account_login', 'account_logout', 'mfa_authenticate'}:
            return None
        # Machines authenticate with their own token. Only views that enforce it qualify.
        if request.resolver_match.namespace == 'runner_api' and getattr(view, 'runner_only', False):
            return None
        user = request.user
        if not user.is_authenticated:
            login = redirect('account_login')
            if request.method == 'GET' and request.resolver_match.namespace == 'runners':
                # A notice opens one request. Signing in should lead to it, not to the first page.
                login['Location'] += '?' + urlencode({'next': request.get_full_path()})
            return login
        if not is_admin(user):
            return HttpResponseForbidden()
        records = get_authentication_records(request, user)
        if (len(records) < 2 or records[-2]['method'] != 'password'
                or records[-1]['method'] != 'mfa'
                or records[-1].get('type') != 'totp'
                or not Authenticator.objects.filter(
                    user=user, type='totp', pk=records[-1].get('id')
                ).exists()):
            return HttpResponseForbidden()
