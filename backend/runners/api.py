"""Outbound-only protocol for runners.

A runner calls these routes with its own token. The administrator gate skips this
namespace, so every view here must be wrapped in ``runner_view``.
"""
import hashlib
import json
from datetime import timedelta
from functools import wraps

from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .cards import clean_card
from .models import Job, JobEvent, Project, Runner

MAX_BODY = 512 * 1024
MAX_PROJECTS = 500
SEEN_EVERY = timedelta(seconds=30)  # Runners call every few seconds. Avoid a write each time.


class BadRequest(Exception):
    pass


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def runner_view(view):
    @csrf_exempt
    @wraps(view)
    def wrapped(request, **kwargs):
        scheme, _, token = request.headers.get('Authorization', '').partition(' ')
        runner = None
        if scheme == 'Bearer' and 32 <= len(token) <= 128:
            runner = Runner.objects.filter(token_sha256=digest(token)).first()
        if not runner:
            return JsonResponse({'error': 'Unknown runner'}, status=401)
        if request.method != 'POST':
            return JsonResponse({'error': 'Use POST'}, status=405)
        try:
            if len(request.body) > MAX_BODY:
                raise BadRequest('Too large')
            body = json.loads(request.body)
            if not isinstance(body, dict):
                raise BadRequest('Expected an object')
            now = timezone.now()
            if not runner.last_seen or now - runner.last_seen > SEEN_EVERY:
                Runner.objects.filter(pk=runner.pk).update(last_seen=now)
            return view(runner, body, **kwargs)
        except (BadRequest, ValueError) as error:
            return JsonResponse({'error': str(error)[:200]}, status=400)
    wrapped.runner_only = True
    return wrapped


def text(row, name, limit, required=True):
    value = row.get(name, '') if isinstance(row, dict) else None
    if (not isinstance(value, str) or len(value) > limit or not value.isprintable()
            or (required and not value.strip())):
        raise BadRequest(f'Invalid {name}')
    return value


def rows(body, name, limit):
    value = body.get(name)
    if not isinstance(value, list) or len(value) > limit:
        raise BadRequest(f'Invalid {name}')
    return value


@runner_view
def hello(runner, body):
    """Let a new installation check its address and token."""
    return JsonResponse({'runner': runner.name})


@runner_view
def sync(runner, body):
    """Replace the runner's inventory. Projects it stops offering stay as history."""
    accounts = [{'name': text(row, 'name', 40), 'provider': text(row, 'provider', 20),
                 'ready': row.get('ready') is True} for row in rows(body, 'accounts', 50)]
    projects = {text(row, 'key', 200): {
        'branch': text(row, 'branch', 200, required=False),
        'commit': text(row, 'commit', 64, required=False),
        'dirty': row.get('dirty') is True, 'available': True,
    } for row in rows(body, 'projects', MAX_PROJECTS)}
    version = text(body, 'version', 20)
    with transaction.atomic():
        if (runner.version, runner.accounts) != (version, accounts):
            Runner.objects.filter(pk=runner.pk).update(version=version, accounts=accounts)
        known = {item.key: item for item in runner.projects.all()}
        runner.projects.filter(available=True).exclude(key__in=projects).update(available=False)
        for key, values in projects.items():
            item = known.get(key) or Project(runner=runner, key=key)
            if item.pk and all(getattr(item, name) == value for name, value in values.items()):
                continue
            for name, value in values.items():
                setattr(item, name, value)
            item.save()
    return JsonResponse({'ok': True})


@runner_view
def claim(runner, body):
    """Hand over the oldest queued job. A runner works on one job at a time."""
    mine = Job.objects.filter(project__runner=runner)
    if not mine.filter(state__in=Job.OPEN).exists():
        return JsonResponse({'job': None})
    now = timezone.now()
    with transaction.atomic():
        # Asking for work means nothing is running there any more. Never retry on its behalf.
        mine.filter(state=Job.State.RUNNING).update(
            state=Job.State.FAILED, error=Job.Error.INTERRUPTED, finished=now)
        job = mine.filter(state=Job.State.QUEUED).select_related('project').order_by('created').first()
        if not job or not Job.objects.filter(pk=job.pk, state=Job.State.QUEUED).update(
                state=Job.State.RUNNING, started=now):
            return JsonResponse({'job': None})
    return JsonResponse({'job': {
        'id': str(job.pk), 'project': job.project.key, 'account': job.account,
    }})


def own_job(runner, key):
    job = Job.objects.filter(pk=key, project__runner=runner).first()
    if not job:
        raise BadRequest('Unknown job')
    return job


@runner_view
def events(runner, body, key):
    """Append progress. Repeated deliveries are ignored. The reply says whether to stop."""
    job = own_job(runner, key)
    if job.state != Job.State.RUNNING:
        return JsonResponse({'cancel': True})
    entries = []
    for row in rows(body, 'events', 200):
        seq = row.get('seq') if isinstance(row, dict) else None
        if type(seq) is not int or not 0 <= seq < 100_000:
            raise BadRequest('Invalid seq')
        entries.append(JobEvent(job=job, seq=seq, text=text(row, 'text', 500)))
    if entries:
        JobEvent.objects.bulk_create(entries, ignore_conflicts=True)
    return JsonResponse({'cancel': job.cancel_requested})


@runner_view
def finish(runner, body, key):
    """Record the outcome once. Repeating the same outcome is harmless."""
    job = own_job(runner, key)
    state = body.get('state')
    if state not in (Job.State.DONE, Job.State.FAILED, Job.State.CANCELLED):
        raise BadRequest('Invalid state')
    error = text(body, 'error', 12, required=False)
    if error not in ('', *Job.Error.values) or (state == Job.State.FAILED) != bool(error):
        raise BadRequest('Invalid error')
    result = clean_card(body.get('result')) if state == Job.State.DONE else None
    changed = Job.objects.filter(pk=job.pk, state=Job.State.RUNNING).update(
        state=state, error=error, result=result, finished=timezone.now(),
        commit=text(body, 'commit', 64, required=False))
    if not changed and job.state != state:
        return JsonResponse({'error': 'Job already closed'}, status=409)
    return JsonResponse({'ok': True})
