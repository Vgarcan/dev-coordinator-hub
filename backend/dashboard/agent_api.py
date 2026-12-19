"""Opt-in, server-to-server integration for the local Django installation."""
import hashlib
import hmac
import json
import os
import re
from uuid import UUID

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods

from .catalogue import DATA, scoped, timeline_data
from .models import AgentMessage, Evidence


def _error(reason, status):
    return JsonResponse({'error': reason}, status=status)


def _identity(request, project, permission):
    """Accept only explicit bearer credentials. Ignore session cookies entirely."""
    config = os.environ.get('DCH_AGENT_GRANTS')
    if not config:
        return _error('API disabled', 404)
    # A local reverse proxy may have a loopback peer address. Reserve plain
    # HTTP for direct development clients with an explicit local Host.
    if not request.is_secure():
        local_host = re.fullmatch(r'(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?',
                                  request.get_host().lower())
        forwarded = any(name in request.headers for name in (
            'Forwarded', 'X-Forwarded-For', 'X-Forwarded-Proto', 'X-Forwarded-Host',
        ))
        if forwarded or not local_host or request.META.get('REMOTE_ADDR') not in ('127.0.0.1', '::1'):
            return _error('HTTPS required', 403)
    header = request.headers.get('Authorization', '')
    if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43,128}', header):
        return _error('Bearer token required', 401)
    digest = hashlib.sha256(header[7:].encode('ascii')).hexdigest()
    try:
        grants = json.loads(config)
        if not isinstance(grants, list):
            raise ValueError
        matches = [g for g in grants if isinstance(g, dict)
                   and isinstance(g.get('sha256'), str) and g['sha256'].isascii()
                   and hmac.compare_digest(g['sha256'], digest)]
    except (ValueError, TypeError):
        return _error('Invalid API configuration', 503)
    if len(matches) != 1:
        return _error('Invalid credential', 401)
    grant = matches[0]
    if (not isinstance(grant.get('actor'), str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', grant['actor'])
            or not isinstance(grant.get('projects'), list) or project not in grant['projects']
            or not isinstance(grant.get('scopes'), list) or permission not in grant['scopes']):
        return _error('Access denied', 403)
    return grant['actor']


@never_cache
@require_GET
def context(request, project):
    """Return only the approved example project, never the staff inventory."""
    actor = _identity(request, project, 'context:read')
    if not isinstance(actor, str):
        return actor
    record = next((p for p in DATA['projects'] if p['id'] == project), None)
    if record is None:
        return _error('Unknown project', 404)
    return JsonResponse({
        'source': 'demo', 'project': record, 'timeline': timeline_data(project), 'stories': scoped('stories', project),
        'sprints': scoped('sprints', project), 'tasks': scoped('tasks', project),
        'threads': [{key: t[key] for key in ('id', 'task', 'title')}
                    for t in scoped('threads', project)],
    })


# This machine-to-machine endpoint has no cookie/session authentication.
# A separate bearer grant is required for each operation, including reads.
@csrf_exempt
@never_cache
@require_http_methods(['GET', 'POST'])
def messages(request, project, thread):
    """Store plain text on a known thread. A message cannot authorise or execute work."""
    permission = 'messages:write' if request.method == 'POST' else 'messages:read'
    actor = _identity(request, project, permission)
    if not isinstance(actor, str):
        return actor
    if not any(t['id'] == thread for t in scoped('threads', project)):
        return _error('Unknown thread', 404)
    rows = AgentMessage.objects.filter(project=project, thread=thread)
    if request.method == 'GET':
        cursor = request.GET.get('after', '0')
        if not re.fullmatch('[0-9]{1,18}', cursor):
            return _error('Invalid cursor', 400)
        page = rows.filter(pk__gt=int(cursor)).order_by('pk').values(
            'id', 'message_id', 'actor', 'created', 'text',
        )[:100]
        page = list(page)
        evidence = Evidence.objects.filter(reply_id__in=[row['id'] for row in page]).defer('image')
        grouped = {}
        for item in evidence.order_by('created'):
            grouped.setdefault(item.reply_id, []).append({
                'id': item.pk, 'caption': item.caption, 'created': item.created,
                'url': reverse('dashboard:evidence-image', args=[project, item.pk]),
            })
        for row in page:
            row['evidence'] = grouped.get(row['id'], [])
        return JsonResponse({'messages': page})
    if request.content_type != 'application/json':
        return _error('Expected JSON', 415)
    try:
        if int(request.META.get('CONTENT_LENGTH') or 0) > 16384 or len(request.body) > 16384:
            return _error('Message too large', 413)
        body = json.loads(request.body.decode('utf-8'))
        if not isinstance(body, dict) or set(body) != {'message_id', 'text'}:
            raise ValueError
        message_id = UUID(str(body['message_id']))
        text = body['text']
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000 or '\x00' in text:
            raise ValueError
        text = text.strip()
        text.encode('utf-8')
    except RequestDataTooBig:
        return _error('Message too large', 413)
    except (ValueError, TypeError, RecursionError):
        return _error('Expected a UUID and 1–2000 characters of text', 400)
    row, created = rows.get_or_create(
        project=project, thread=thread, actor=actor, message_id=message_id, defaults={'text': text},
    )
    if row.text != text:
        return _error('Message ID already used', 409)
    return JsonResponse({'id': row.pk, 'created': created}, status=201 if created else 200)
