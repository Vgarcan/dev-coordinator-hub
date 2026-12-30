"""Ask for a fresh phone code before the changes that widen what agents can reach."""
from functools import wraps
import time

from allauth.mfa.base.internal.flows import check_rate_limit
from allauth.mfa.models import Authenticator
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import redirect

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
        return 'Demasiados intentos. Espera unos minutos.'
    if not totp or not totp.wrap().validate_code(request.POST.get('code', '').strip()[:10]):
        return 'Código incorrecto o ya usado. Espera al siguiente y vuelve a probar.'
    clear()
    request.session[KEY] = time.time() + SECONDS
    return ''


def needs_code(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not unlocked(request):
            messages.error(request, 'Escribe primero el código de tu móvil para hacer ese cambio.')
            return redirect('runners:settings')
        return view(request, *args, **kwargs)
    return wrapped
