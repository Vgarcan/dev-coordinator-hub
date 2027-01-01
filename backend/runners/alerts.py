"""Tell the owner, on the devices they chose, that a project needs them. The notice says which project and what for, never the content.

It uses Web Push: the browser's own service carries the message, encrypted here so that only that browser can read it
(RFC 8291), and signed so that nobody else can send one (RFC 8292). The signing key comes from DJANGO_SECRET_KEY.
"""
from base64 import urlsafe_b64decode, urlsafe_b64encode
from functools import lru_cache
import json
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.db import connection
from django.urls import reverse

from . import budgets, faces
from .models import Device, Job, Relay

# The services of the usual browsers. Office sends nothing anywhere else, whatever a browser says.
SERVICES = ('fcm.googleapis.com', 'jmt17.google.com', '.push.services.mozilla.com', '.push.apple.com', '.notify.windows.com')
CURVE = ec.SECP256R1()
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
WORDS = {
    Relay.Hold.QUESTION: 'It needs your answer to go on.', Relay.Hold.PLAN: 'It wants to hire help and needs your permission.',
    Relay.Hold.REVIEW: 'A note is ready for you to read.', Relay.Hold.BUDGET: 'It reached the most tokens you allowed.',
    Relay.Hold.CHANGE: 'A change is ready for you to accept.',
    Relay.Hold.UNKNOWN: 'It stopped because the tokens used are not known.',
}


class AlertError(Exception):
    """In the owner's words."""


def encode(data):
    return urlsafe_b64encode(data).rstrip(b'=').decode()


def decode(text):
    return urlsafe_b64decode(text + '=' * (-len(text) % 4))


def known_service(address):
    parts = urlsplit(address)
    host = parts.hostname or ''
    return parts.scheme == 'https' and parts.port in (None, 443) and not parts.username and any(
        host == name or name.startswith('.') and host.endswith(name) for name in SERVICES)


def _derive(secret, salt, info, length):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def _point(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


@lru_cache(maxsize=2)
def _signer(secret):
    return ec.derive_private_key(int.from_bytes(_derive(secret.encode(), b'', b'dev-office web push', 48)) % (ORDER - 1) + 1, CURVE)


def signer():
    return _signer(settings.SECRET_KEY)


def public_key():
    """What a browser needs to accept notices only from this Office."""
    return encode(_point(signer()))


def encrypt(message, p256dh, auth, salt=None, ephemeral=None):
    """One aes128gcm record, as RFC 8291 describes. The last two are only for its published example."""
    salt, ephemeral = salt or os.urandom(16), ephemeral or ec.generate_private_key(CURVE)
    theirs, ours = decode(p256dh), _point(ephemeral)
    shared = ephemeral.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, theirs))
    secret = _derive(shared, decode(auth), b'WebPush: info\0' + theirs + ours, 32)
    key, nonce = _derive(secret, salt, b'Content-Encoding: aes128gcm\0', 16), _derive(secret, salt, b'Content-Encoding: nonce\0', 12)
    return salt + (4096).to_bytes(4) + bytes([len(ours)]) + ours + AESGCM(key).encrypt(nonce, message + b'\x02', None)


def authorization(address):
    parts = urlsplit(address)
    head, body = ({'typ': 'JWT', 'alg': 'ES256'}, {'aud': f'https://{parts.hostname}', 'exp': int(time.time()) + 12 * 3600, 'sub': settings.PUSH_CONTACT})
    text = '.'.join(encode(json.dumps(part, separators=(',', ':')).encode()) for part in (head, body))
    r, s = decode_dss_signature(signer().sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    return f'vapid t={text}.{encode(r.to_bytes(32) + s.to_bytes(32))}, k={public_key()}'


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def send(device, data):
    """Hand one notice to the browser's service. A browser that no longer wants them is forgotten."""
    if not known_service(device.endpoint):
        raise AlertError('That browser uses a service Office does not know.')
    body = encrypt(json.dumps(data).encode(), device.p256dh, device.auth)
    request = Request(device.endpoint, data=body, method='POST', headers={
        'Content-Type': 'application/octet-stream', 'Content-Encoding': 'aes128gcm', 'TTL': '86400', 'Urgency': 'high',
        'Authorization': authorization(device.endpoint)})
    try:
        with build_opener(_NoRedirects).open(request, timeout=10):
            problem = ''
    except HTTPError as error:
        if error.code in (404, 410):
            Device.objects.filter(pk=device.pk).delete()
            raise AlertError('That browser has turned notifications off. Turn them on there again.') from None
        problem = f'The browser\'s service answered {error.code}.'
    except (URLError, OSError) as error:
        problem = f'The browser\'s service could not be reached: {str(getattr(error, "reason", error))[:120]}.'
    if problem != device.problem:
        Device.objects.filter(pk=device.pk).update(problem=problem)
    if problem:
        raise AlertError(problem)


def _deliver(devices, data):
    try:
        for device in devices:
            try:
                send(device, data)
            except (AlertError, ValueError):
                pass  # Settings shows it next to that device.
    finally:
        connection.close()  # This runs in a thread of its own.


def _later(devices, data):
    threading.Thread(target=_deliver, args=(devices, data), daemon=True).start()


def _icon(project, who):
    """The photo of who calls. The browser asks this site for it, so it is only seen while signed in."""
    found = faces.find(faces.known(), project.pk, who)
    return f'{reverse("runners:agent-photo", args=[found[0]])}?v={found[1]}' if found else ''


def tell(project, words, url, who=''):
    """Send it without making anybody wait."""
    devices = list(Device.objects.filter(user__is_active=True)) if project.alerts else []
    if devices:
        from .needs import Needs
        _later(devices, {'count': Needs().total, 'title': project.title, 'body': words, 'url': url, 'tag': f'project-{project.pk}', 'tone': project.tone, 'icon': _icon(project, who)})


def after(job):
    """An agent has finished. Tell the owner only when it is their turn."""
    if job.state == Job.State.CANCELLED:
        return
    url, words = job.url, 'The answer is ready.'
    if job.state == Job.State.FAILED:
        words = 'The request failed. Look at what to do.'
    elif job.relay_id:
        relay = Relay.objects.get(pk=job.relay_id)
        if relay.state == 'waiting':
            words, url = WORDS[relay.hold], url + '#decide'
        elif relay.state != 'done':
            if not budgets.why(job.project):
                return
            words, url = 'Its weekly budget is used up. The work waits for you.', reverse('runners:project', args=[job.project_id]) + '#budget'
    elif job.kind == Job.Kind.CARD:
        words = 'The summary is ready for you to review.'
    tell(job.project, words, url, job.agent)
