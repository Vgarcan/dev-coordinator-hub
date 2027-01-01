"""Which devices receive notices, and which projects send them."""
from hashlib import sha256
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.staticfiles import finders
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from . import alerts
from .models import Device, Project
from .office import active_projects
from .settings_views import back, note

DEVICES = 10
SYSTEMS = (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Android'), ('Windows', 'Windows'), ('Macintosh', 'Mac'), ('Linux', 'Linux'))
BROWSERS = (('Edg', 'Edge'), ('OPR', 'Opera'), ('Firefox', 'Firefox'), ('SamsungBrowser', 'Samsung Internet'), ('Chrome', 'Chrome'), ('Safari', 'Safari'))


def named(agent):
    """A name the owner recognises, from what the browser says about itself."""
    system, browser = (next((name for mark, name in rows if mark in agent), '') for rows in (SYSTEMS, BROWSERS))
    return ' on '.join(filter(None, (browser, system))) or 'A browser'


def context():
    devices = list(Device.objects.order_by('-created'))
    for device in devices:
        device.mark = sha256(device.endpoint.encode()).hexdigest()[:16]
    return {'devices': devices, 'push_key': alerts.public_key(), 'tones': Project.Tone.choices, 'alert_projects': list(active_projects())}


@staff_member_required
@require_POST
def add(request):
    """The browser gives its address and its keys after the owner accepts in it."""
    endpoint, p256dh, auth = (request.POST.get(name, '') for name in ('endpoint', 'p256dh', 'auth'))
    problem = ('The browser sent something Office does not understand.' if len(endpoint) > 1000 or not re.fullmatch(r'[A-Za-z0-9_-]{87}', p256dh)
               or not re.fullmatch(r'[A-Za-z0-9_-]{22}', auth) else
               f'This browser uses a notification service Office does not know: {urlsplit(endpoint).hostname}.' if not alerts.known_service(endpoint) else '')
    if problem:
        messages.error(request, problem)
        return back('alerts')
    name = named(request.headers.get('User-Agent', ''))
    Device.objects.update_or_create(endpoint=endpoint, defaults={'user': request.user, 'p256dh': p256dh, 'auth': auth, 'name': name, 'problem': ''})
    for old in Device.objects.order_by('-created')[DEVICES:]:
        old.delete()
    note(request, f'Notifications on: {name}.')
    return back('alerts')


@staff_member_required
@require_POST
def remove(request, pk):
    item = get_object_or_404(Device, pk=pk)
    item.delete()
    note(request, f'Notifications off: {item.name}.')
    return back('alerts')


@staff_member_required
@require_POST
def test(request, pk):
    try:
        alerts.send(get_object_or_404(Device, pk=pk), {
            'title': settings.SITE_NAME, 'body': 'Notifications work on this device.', 'url': reverse('runners:settings') + '?tab=alerts', 'tag': 'test', 'tone': 'soft'})
        messages.success(request, 'Sent. It should arrive in a few seconds.')
    except alerts.AlertError as error:
        messages.error(request, str(error))
    return back('alerts')


@staff_member_required
@require_POST
def projects(request):
    """Which projects may call the owner, and with which sound."""
    for project in active_projects():
        tone = request.POST.get(f'tone-{project.pk}', '')
        if tone in Project.Tone.values:
            Project.objects.filter(pk=project.pk).update(tone=tone, alerts=request.POST.get(f'alerts-{project.pk}') == 'on')
    messages.success(request, 'Notifications saved.')
    return back('alerts')


@staff_member_required
@require_GET
def worker(request):
    """The small program the browser keeps to show notices. It has to live at the root of the site."""
    with open(finders.find('runners/sw.js') or settings.STATIC_ROOT / 'runners/sw.js', encoding='utf-8') as file:
        return HttpResponse(file.read(), content_type='text/javascript; charset=utf-8')
