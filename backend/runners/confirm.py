"""Ask for a fresh phone code before the changes that widen what agents can reach."""
from functools import wraps
import time

from allauth.mfa.base.internal.flows import check_rate_limit
from allauth.mfa.models import Authenticator
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.urls import reverse

SECONDS = 600
KEY = 'settings_unlocked_until'


def unlocked(request):
    return request.session.get(KEY, 0) > time.time()


def unlock(request):
    """Return an error message, or an empty string when the code is right. Each code works once."""
    totp = Authenticator.objects.filter(user=request.user, type=Authenticator.Type.TOTP).first()
    try:
        clear = check_rate_limit(request.user)
    except ValidationError:
        return 'Too many attempts. Wait a few minutes.'
    if not totp or not totp.wrap().validate_code(request.POST.get('code', '').strip()[:10]):
        return 'Wrong or already used code. Wait for the next one and try again.'
    clear()
    request.session[KEY] = time.time() + SECONDS
    return ''


def needs_code(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not unlocked(request):
            messages.error(request, 'Type the code from your phone first to make that change.')
            tab = next((name for name in ('projects', 'accounts') if f'/{name}/' in request.path), 'servers')
            return redirect(reverse('runners:settings') + f'?tab={tab}')
        return view(request, *args, **kwargs)
    return wrapped
