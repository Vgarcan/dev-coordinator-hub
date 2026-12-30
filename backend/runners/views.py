"""Projects and jobs. These screens only queue work: nothing here runs a command."""
from uuid import UUID

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .glossary import IDEAS
from .models import Account, Agent, Job, Project, Runner
from .office import active_projects, week_total, with_usage
from .roles import ROLES


def team_of(project):
    """The project's own agents first, then the ones that help on every project of its server."""
    return Agent.objects.filter(Q(project=project) | Q(project=None), account__runner=project.runner_id).select_related(
        'account').order_by(F('project').asc(nulls_last=True), 'name')


def ready_agents(project):
    return team_of(project).filter(account__ready=True)


def back(request, name, *args):
    """Return to the screen where the button was, if it is one of ours."""
    target = request.POST.get('next', '')
    if target.startswith('/') and url_has_allowed_host_and_scheme(target, None):
        return redirect(target)
    return redirect(name, *args)


@staff_member_required
def index(request):
    projects = list(active_projects())
    opened = {job.project_id: job for job in Job.objects.filter(state__in=Job.OPEN)}
    for item in projects:
        item.open_job = opened.get(item.pk)
    return render(request, 'runners/index.html', {
        'projects': projects, 'waiting': Project.objects.filter(enabled=False, available=True).count(),
        'runners': Runner.objects.exclude(token_sha256=None),
    })


@staff_member_required
def project(request, pk):
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    jobs = list(item.jobs.select_related('project')[:10])
    try:
        previous = item.jobs.filter(pk=UUID(request.GET.get('repeat', ''))).first()
    except ValueError:
        previous = None
    team = with_usage(team_of(item), item.jobs)
    taken = {agent.role for agent in team if agent.project_id}
    return render(request, 'runners/project.html', {
        'project': item, 'jobs': jobs, 'team': team, 'week': week_total(item.jobs), 'ideas': IDEAS,
        'agents': [agent for agent in team if agent.account.ready],
        'templates': [(key, role) for key, role in ROLES.items() if key not in taken], 'starting': not taken,
        'accounts': Account.objects.filter(runner=item.runner_id).order_by('-ready', 'name'),
        'open_job': next((job for job in jobs if job.is_open), None),
        'prompt': previous.prompt if previous else '',
        'chosen_agent': previous.agent if previous else jobs[0].agent if jobs else '',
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
        messages.error(request, 'That project or that agent is not available right now.')
    elif kind == Job.Kind.ASK and not 0 < len(prompt) <= 8000:
        messages.error(request, 'Write the request (8000 characters at most).')
    else:
        try:
            with transaction.atomic():
                created = Job.objects.create(
                    project=item, kind=kind, agent=agent.name, account=agent.account.name,
                    model=agent.effective_model, effort=agent.effort, instructions=agent.instructions,
                    prompt=prompt if kind == Job.Kind.ASK else '', requested_by=request.user.get_username())
            return redirect('runners:job', key=created.pk)
        except IntegrityError:
            messages.error(request, 'This project already has work in progress.')
    return redirect('runners:project', pk=pk)


@staff_member_required
def job(request, key):
    item = get_object_or_404(Job.objects.select_related('project__runner'), pk=key)
    page, _, anchor = (item.fix[2] if item.fix else '').partition('#')
    return render(request, 'runners/job.html', {
        'job': item, 'project': item.project, 'events': item.events.all(),
        'fix_url': reverse('runners:' + page) + (anchor and '#' + anchor) if page else '',
    })


@staff_member_required
@require_POST
def cancel(request, key):
    get_object_or_404(Job, pk=key)
    # A queued job never started, so it closes here. A running one is stopped by its runner.
    Job.objects.filter(pk=key, state=Job.State.QUEUED).update(
        state=Job.State.CANCELLED, finished=timezone.now())
    Job.objects.filter(pk=key, state=Job.State.RUNNING).update(cancel_requested=True)
    return back(request, 'runners:job', key)


@staff_member_required
@require_POST
def review(request, key):
    """The card becomes the project's card only when the owner accepts it."""
    with transaction.atomic():
        item = get_object_or_404(Job.objects.select_related('project'), pk=key)
        accepted = request.POST.get('decision') == 'accept'
        if Job.objects.filter(pk=key, kind=Job.Kind.CARD, state=Job.State.DONE, accepted=None).update(accepted=accepted):
            if accepted:
                Project.objects.filter(pk=item.project_id).update(
                    card=item.result, card_commit=item.commit, card_at=timezone.now())
            messages.success(request, 'Summary saved.' if accepted else 'Summary discarded.')
    return back(request, 'runners:project', item.project_id)
