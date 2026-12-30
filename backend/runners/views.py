"""Projects and jobs. These screens only queue work: nothing here runs a command."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Agent, Job, Project, Runner


def ready_agents(project):
    return Agent.objects.filter(account__runner=project.runner_id, account__ready=True).select_related('account')


@staff_member_required
def index(request):
    return render(request, 'runners/index.html', {
        'projects': Project.objects.filter(enabled=True, available=True).select_related('runner'),
        'waiting': Project.objects.filter(enabled=False, available=True).count(),
        'runners': Runner.objects.exclude(token_sha256=None), 'view_label': 'Proyectos',
    })


@staff_member_required
def project(request, pk):
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    jobs = list(item.jobs.all()[:10])
    return render(request, 'runners/project.html', {
        'project': item, 'jobs': jobs, 'view_label': item.key, 'agents': ready_agents(item),
        'open_job': next((job for job in jobs if job.is_open), None),
    })


@staff_member_required
@require_POST
def request_job(request, pk):
    """Queue a card or a written question for an agent whose account is ready on this project's server."""
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    number = request.POST.get('agent', '')
    agent = ready_agents(item).filter(pk=number).first() if number.isascii() and number.isdigit() else None
    prompt = request.POST.get('prompt', '').replace('\x00', '').strip()
    kind = request.POST.get('kind')
    if kind not in Job.Kind.values or not agent or not item.usable:
        messages.error(request, 'Ese proyecto o ese agente no están disponibles ahora.')
    elif kind == Job.Kind.ASK and not 0 < len(prompt) <= 8000:
        messages.error(request, 'Escribe el encargo (máximo 8000 caracteres).')
    else:
        try:
            with transaction.atomic():
                created = Job.objects.create(
                    project=item, kind=kind, agent=agent.name, account=agent.account.name,
                    model=agent.effective_model, effort=agent.effort, instructions=agent.instructions,
                    prompt=prompt if kind == Job.Kind.ASK else '', requested_by=request.user.get_username())
            return redirect('runners:job', key=created.pk)
        except IntegrityError:
            messages.error(request, 'Ya hay un trabajo abierto en este proyecto.')
    return redirect('runners:project', pk=pk)


@staff_member_required
def job(request, key):
    item = get_object_or_404(Job.objects.select_related('project__runner'), pk=key)
    return render(request, 'runners/job.html', {
        'job': item, 'project': item.project, 'events': item.events.all(),
        'view_label': 'Trabajo', 'live': item.is_open,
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
        if Job.objects.filter(pk=key, kind=Job.Kind.CARD, state=Job.State.DONE, accepted=None).update(accepted=accepted) and accepted:
            Project.objects.filter(pk=item.project_id).update(
                card=item.result, card_commit=item.commit, card_at=timezone.now())
    return redirect('runners:project', pk=item.project_id)
