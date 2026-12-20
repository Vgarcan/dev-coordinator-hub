"""Private, explicitly enabled synthetic work allocation and review.

No free-form prompts, repository access, commands, automatic retries or
provider URLs are accepted. Each assignment is a fixed fixture snapshot.
"""
import json
import os
import re
from uuid import UUID, uuid4

from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied, RequestDataTooBig
from django.db import IntegrityError, OperationalError, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_GET

from local_llm.lab_contract import CASES, ERRORS, KIND, PROJECT, STORY, TASK, THREAD
from local_llm.ollama import LABELS, cloud_model
from .agent_api import _identity, _error
from .models import AgentMessage, LabEvent, LabJob

State = LabJob.State


def enabled():
    return os.environ.get('DCH_LAB_ENABLED') == '1'


def worker_names():
    """Only configured project actors holding both job permissions can be assigned."""
    try:
        grants = json.loads(os.environ.get('DCH_AGENT_GRANTS', '[]'))
        return sorted({g['actor'] for g in grants
                       if isinstance(g, dict)
                       and isinstance(g.get('actor'), str)
                       and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', g['actor'])
                       and isinstance(g.get('sha256'), str)
                       and re.fullmatch(r'[a-f0-9]{64}', g['sha256'])
                       and isinstance(g.get('projects'), list) and PROJECT in g['projects']
                       and isinstance(g.get('scopes'), list)
                       and {'jobs:read', 'jobs:write'} <= set(s for s in g['scopes'] if isinstance(s, str))})
    except (ValueError, TypeError):
        return []


def event(job, actor, action):
    LabEvent.objects.create(job=job, actor=actor, action=action)


def public_job(job):
    """The worker gets its immutable instruction, not the expected answer."""
    return {
        'id': str(job.pk), 'kind': KIND, 'project': job.project,
        'story': job.story, 'task': job.task, 'thread': job.thread,
        'worker': job.worker, 'case': job.case, 'diagnostic': job.diagnostic,
        'provider': job.provider, 'model': job.model, 'state': job.state,
        'attempt': str(job.attempt) if job.attempt else None,
        'result': job.result, 'error': job.error, 'reply_id': job.reply_id,
    }


def authorised(request, project, scope):
    if not enabled() or project != PROJECT:
        return _error('Lab unavailable', 404)
    return _identity(request, project, scope)


def json_body(request, keys):
    if request.content_type != 'application/json':
        raise ValueError
    if int(request.META.get('CONTENT_LENGTH') or 0) > 4096 or len(request.body) > 4096:
        raise ValueError
    body = json.loads(request.body)
    if not isinstance(body, dict) or set(body) != keys:
        raise ValueError
    return body


@never_cache
@require_GET
def queue(request, project):
    actor = authorised(request, project, 'jobs:read')
    if not isinstance(actor, str):
        return actor
    jobs = LabJob.objects.filter(project=project, worker=actor, state=State.QUEUED).order_by('created', 'id')[:20]
    return JsonResponse({'jobs': [public_job(job) for job in jobs]})


@never_cache
@require_GET
def detail(request, project, key):
    actor = authorised(request, project, 'jobs:read')
    if not isinstance(actor, str):
        return actor
    job = get_object_or_404(LabJob, project=project, worker=actor, pk=key)
    return JsonResponse(public_job(job))


@csrf_exempt
@never_cache
@require_http_methods(['POST'])
def claim(request, project, key):
    actor = authorised(request, project, 'jobs:write')
    if not isinstance(actor, str):
        return actor
    try:
        json_body(request, set())
    except (ValueError, TypeError, RecursionError, RequestDataTooBig):
        return _error('Expected empty JSON object', 400)
    jobs = LabJob.objects.filter(project=project, worker=actor, pk=key)
    if not jobs.exists():
        return _error('Unknown assignment', 404)
    try:
        with transaction.atomic():
            attempt = uuid4()
            # Conditional write is the claim lock, even on SQLite. An already
            # running claim is never handed out again, even to the same worker.
            if not jobs.filter(state=State.QUEUED).update(
                state=State.RUNNING, attempt=attempt, updated=timezone.now(),
            ):
                return _error('Assignment no longer queued', 409)
            job = jobs.get()
            event(job, actor, 'claimed')
    except IntegrityError:
        return _error('Worker already has a running assignment', 409)
    except OperationalError:
        return _error('Database busy; inspect assignment before retry', 503)
    return JsonResponse(public_job(job))


@csrf_exempt
@never_cache
@require_http_methods(['POST'])
def complete(request, project, key):
    actor = authorised(request, project, 'jobs:write')
    if not isinstance(actor, str):
        return actor
    try:
        body = json_body(request, {'attempt', 'result', 'error'})
        attempt = UUID(str(body['attempt']))
        result, error = body['result'], body['error']
        if not isinstance(result, str) or not isinstance(error, str):
            raise ValueError
        if not ((result in LABELS and not error) or (not result and error in ERRORS)):
            raise ValueError
    except (ValueError, TypeError, RecursionError, RequestDataTooBig):
        return _error('Invalid completion payload', 400)
    jobs = LabJob.objects.filter(project=project, worker=actor, pk=key, attempt=attempt)
    if not jobs.exists():
        return _error('Unknown assignment or attempt', 404)
    try:
        with transaction.atomic():
            # Persist the result, associated thread reply and audit event together.
            state = State.FAILED if error else State.REVIEW
            if not jobs.filter(state=State.RUNNING).update(
                state=state, result=result, error=error, updated=timezone.now(),
            ):
                job = jobs.get()
                if (job.reply_id and job.result == result and job.error == error
                        and job.state in (State.REVIEW, State.DONE, State.REJECTED, State.FAILED)):
                    return JsonResponse(public_job(job))
                return _error('Assignment already closed or result differs', 409)
            job = jobs.get()
            text = (f'Lab assignment {job.pk} · {job.provider}/{job.model} · '
                    f'{("Failure: " + error) if error else ("Classification: " + result)}. '
                    'Synthetic diagnostic; not proof of repository changes.')
            # The worker does not need general messages:write permission. This
            # reply is generated server-side and bound to this assignment.
            job.reply = AgentMessage.objects.create(
                project=project, thread=job.thread, actor=actor, message_id=job.pk, text=text,
            )
            job.save(update_fields=['reply'])
            event(job, actor, 'failed' if error else 'result_received')
    except IntegrityError:
        return _error('Conflicting reply; assignment unchanged', 409)
    except OperationalError:
        return _error('Database busy; inspect assignment before retry', 503)
    return JsonResponse(public_job(job))


@never_cache
@staff_member_required
@require_http_methods(['GET', 'POST'])
def staff_lab(request):
    if not enabled():
        raise Http404
    if not request.user.has_perm('dashboard.view_labjob'):
        raise PermissionDenied
    owner = f'staff-{request.user.pk}'
    workers = worker_names()
    error, status = '', 200
    if request.method == 'POST':
        try:
            action = request.POST.get('action')
            key = UUID(request.POST.get('key', ''))
            if action == 'assign':
                if not request.user.has_perm('dashboard.add_labjob'):
                    raise PermissionDenied
                case, worker = request.POST.get('case'), request.POST.get('worker')
                provider, model = request.POST.get('provider'), request.POST.get('model', '').strip()
                if provider == 'fixture':
                    model = 'fixture-v1'
                elif (provider != 'ollama' or not re.fullmatch(r'[A-Za-z0-9_./:-]{1,120}', model)
                      or cloud_model(model)):
                    raise ValueError('Select a local model or the fixture simulator.')
                if case not in CASES or worker not in workers:
                    raise ValueError('Choose an approved case and configured worker.')
                diagnostic, expected = CASES[case]
                values = dict(project=PROJECT, story=STORY, task=TASK, thread=THREAD,
                              case=case, diagnostic=diagnostic, expected=expected,
                              worker=worker, provider=provider, model=model, owner=owner)
                with transaction.atomic():
                    job, created = LabJob.objects.get_or_create(pk=key, defaults=values)
                    if any(getattr(job, field) != value for field, value in values.items()):
                        raise ValueError('Assignment identifier already used.')
                    if created:
                        event(job, owner, 'assigned')
            elif action in ('accept', 'reject', 'cancel'):
                if not request.user.has_perm('dashboard.change_labjob'):
                    raise PermissionDenied
                jobs = LabJob.objects.filter(project=PROJECT, pk=key)
                job = get_object_or_404(jobs)
                allowed = (State.QUEUED, State.RUNNING, State.REVIEW) if action == 'cancel' else (State.REVIEW,)
                target = {'accept': State.DONE, 'reject': State.REJECTED, 'cancel': State.CANCELLED}[action]
                # A misclassification cannot be accepted as a passing benchmark.
                if action == 'accept' and job.result != job.expected:
                    raise ValueError('Result does not match the benchmark; reject it instead.')
                with transaction.atomic():
                    if not jobs.filter(state__in=allowed).update(state=target, updated=timezone.now()):
                        raise ValueError('Assignment state changed. Refresh and review.')
                    event(job, owner, action)
            else:
                raise ValueError('Unknown action.')
            return redirect(reverse('dashboard:lab') + '?job=' + str(key))
        except (ValueError, TypeError) as exc:
            error, status = str(exc)[:160], 400
        except (IntegrityError, OperationalError):
            error, status = 'Database conflict. Refresh and inspect the assignment.', 409
    jobs = LabJob.objects.filter(project=PROJECT).select_related('reply').prefetch_related('events').order_by('-created')
    selected = None
    if request.GET.get('job'):
        try:
            selected = get_object_or_404(jobs, pk=UUID(request.GET['job']))
        except ValueError:
            raise Http404
    return render(request, 'dashboard/lab.html', {
        'workers': workers, 'cases': CASES.items(), 'key': uuid4(),
        'jobs': jobs[:30], 'selected': selected, 'error': error,
    }, status=status)
