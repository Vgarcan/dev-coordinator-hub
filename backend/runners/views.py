"""Administrator screens. They only queue work: nothing here runs a command."""
import re
import secrets

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .api import digest
from .models import Job, Project, Runner


@staff_member_required
def index(request, issued=None):
    runners = Runner.objects.prefetch_related(
        Prefetch('projects', Project.objects.filter(available=True)))
    return render(request, 'runners/index.html', {
        'runners': runners, 'issued': issued, 'view_label': 'Proyectos',
        'office_url': request.build_absolute_uri('/').rstrip('/'),
    })


def issue(request, runner):
    """Show a new token once. Any previous token stops working immediately."""
    token = secrets.token_urlsafe(32)
    runner.token_sha256 = digest(token)
    runner.save(update_fields=['token_sha256'])
    return index(request, issued={'name': runner.name, 'token': token})


@staff_member_required
@require_POST
def add(request):
    name = request.POST.get('name', '').strip()
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}', name):
        messages.error(request, 'Usa letras, números, guion o guion bajo (máximo 40).')
        return redirect('runners:index')
    runner, created = Runner.objects.get_or_create(name=name)
    if not created:
        messages.error(request, f'Ya existe un runner llamado {name}.')
        return redirect('runners:index')
    return issue(request, runner)


@staff_member_required
@require_POST
def new_token(request, pk):
    return issue(request, get_object_or_404(Runner, pk=pk))


@staff_member_required
@require_POST
def revoke(request, pk):
    runner = get_object_or_404(Runner, pk=pk)
    Runner.objects.filter(pk=pk).update(token_sha256=None)
    messages.success(request, f'{runner.name} ya no puede conectarse.')
    return redirect('runners:index')


@staff_member_required
def project(request, pk):
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    jobs = list(item.jobs.all()[:10])
    return render(request, 'runners/project.html', {
        'project': item, 'jobs': jobs, 'view_label': item.key,
        'open_job': next((job for job in jobs if job.is_open), None),
    })


@staff_member_required
@require_POST
def request_card(request, pk):
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    account = request.POST.get('account', '')
    if not item.available or not item.commit or account not in item.runner.ready_accounts:
        messages.error(request, 'Ese proyecto o esa cuenta no están disponibles ahora.')
        return redirect('runners:project', pk=pk)
    try:
        with transaction.atomic():
            created = Job.objects.create(project=item, account=account,
                                         requested_by=request.user.get_username())
    except IntegrityError:
        messages.error(request, 'Ya hay un trabajo abierto en este proyecto.')
        return redirect('runners:project', pk=pk)
    return redirect('runners:job', key=created.pk)


@staff_member_required
def job(request, key):
    item = get_object_or_404(Job.objects.select_related('project__runner'), pk=key)
    return render(request, 'runners/job.html', {
        'job': item, 'project': item.project, 'events': item.events.all(),
        'view_label': 'Trabajo',
    })


@staff_member_required
@require_POST
def cancel(request, key):
    get_object_or_404(Job, pk=key)
    # A queued job never started, so it closes here. A running one is stopped by its runner.
    Job.objects.filter(pk=key, state=Job.State.QUEUED).update(
        state=Job.State.CANCELLED, finished=timezone.now())
    Job.objects.filter(pk=key, state=Job.State.RUNNING).update(cancel_requested=True)
    return redirect('runners:job', key=key)


@staff_member_required
@require_POST
def review(request, key):
    """The card becomes the project's card only when the owner accepts it."""
    with transaction.atomic():
        item = get_object_or_404(Job.objects.select_related('project'), pk=key)
        accepted = request.POST.get('decision') == 'accept'
        if Job.objects.filter(pk=key, state=Job.State.DONE, accepted=None).update(accepted=accepted) and accepted:
            Project.objects.filter(pk=item.project_id).update(
                card=item.result, card_commit=item.commit, card_at=timezone.now())
    return redirect('runners:project', pk=item.project_id)
