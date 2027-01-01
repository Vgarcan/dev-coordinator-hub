"""Projects and jobs. These screens only queue work: nothing here runs a command."""
from itertools import zip_longest
from uuid import UUID

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import budgets, desk, files, git_history, goals, keys, lists, notebook, pictures, relays, tabs, threads, undo, works
from .faces import PhotoError
from .glossary import IDEAS
from .models import HISTORY_SINCE, Account, Agent, History, Job, Picture, Project, Relay, Runner
from .needs import Needs
from .office import active_projects, mark_read, next_review, requests, waiting_relays, week_total, with_usage
from .roles import RECIPES, ROLES


def team_of(project):
    """The project's own agents first, then the ones that help on every project of its server. Nobody with a post."""
    return Agent.objects.filter(Q(project=project) | Q(project=None), account__runner=project.runner_id, post='').select_related(
        'account').order_by(F('project').asc(nulls_last=True), 'name')


def ready_agents(project):
    return team_of(project).filter(account__ready=True)


def back(request, name, *args):
    """Return to the screen where the button was, if it is one of ours."""
    target = request.POST.get('next', '').rstrip('?')
    if target.startswith('/') and url_has_allowed_host_and_scheme(target, None):
        return redirect(target)
    return redirect(name, *args)


@staff_member_required
def index(request):
    projects = list(active_projects())
    weeks = budgets.of(projects)
    opened = {job.project_id: job for job in Job.objects.filter(state__in=Job.OPEN)}
    for item in projects:
        item.open_job = opened.get(item.pk)
        item.week, item.spot = weeks[item.pk], f'project:{item.pk}'
    return render(request, 'runners/index.html', {
        'projects': projects, 'waiting': Project.objects.filter(enabled=False, available=True).count(),
        'runners': Runner.objects.exclude(token_sha256=None),
    })


@staff_member_required
def project(request, pk):
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    jobs = list(requests(item)[:10])
    try:
        previous = item.jobs.select_related('relay').filter(pk=UUID(request.GET.get('repeat', ''))).first()
    except ValueError:
        previous = None
    team = with_usage(team_of(item), item.jobs)
    taken = {agent.role for agent in team if agent.project_id}
    agents = [agent for agent in team if agent.account.ready]
    manager, open_job = desk.manager_of(item), next((job for job in jobs if job.is_open), None)
    recipes = [(name, order) for name, order in RECIPES if {agent.role for agent in agents}.issuperset(order)]
    again = previous.relay if previous else None
    # The order to start from: the one being repeated, or the first usual one this team can do.
    managed = bool(manager and again and again.managed and again.steps[0]['part'] != 'direct')
    wording = (again or previous).prompt if previous else ''
    again = None if again and again.managed else again
    order = ([next((agent.pk for agent in agents if agent.name == plan['agent']), None) for plan in again.steps] if again else
             [next(agent.pk for agent in agents if agent.role == role) for role in recipes[0][1]] if recipes else [])
    # An agent the owner calls directly lives with the team, unless there is nobody else to write to.
    direct = bool(previous and not managed)
    departments = with_usage([manager, *desk.heads(item)], item.jobs) if manager else []
    tab = 'team' if manager and direct else tabs.chosen(request, {key: title for key, title in tabs.PROJECT.items() if key not in tabs.PAGES})
    # The questions of the manager are answered right here, so they are not repeated as rows.
    waits = [row for row in Needs(item).of_project if not (manager and isinstance(row['thing'], Relay))] if tab == 'overview' else []
    return render(request, 'runners/project.html', {
        'waits': waits, 'tab': tab, 'tabs': tabs.of_project(item, tab), 'allowance': budgets.of([item])[item.pk], 'before': budgets.before(item),
        'project': item, 'jobs': jobs, 'team': team, 'week': week_total(item.jobs), 'ideas': IDEAS,
        'agents': agents, 'recipes': recipes, 'again': again, 'usual': relays.usual(item), 'budgets': relays.BUDGETS,
        'budget': again.max_tokens if again else relays.BUDGETS[1],
        'steps': list(zip_longest(range(1, relays.MAX_STEPS + 1), order)),
        'manager': manager, 'departments': departments, 'people': departments or team[:6],
        'waiting': [relay for relay in waiting_relays(item)[:5] if not open_job or relay.pk != open_job.relay_id],
        'page': lists.page(request, notebook.decisions(item)), 'files_known': item.file_notes.count(),
        'templates': [(key, role) for key, role in ROLES.items() if key not in taken], 'starting': not taken and not item.runner.manages,
        'accounts': Account.objects.filter(runner=item.runner_id).order_by('-ready', 'name'),
        'goals': list(goals.of(item).filter(state__in=['active', 'planned'])[:6]), 'open_job': open_job, 'picture': History.objects.filter(project=item).first(),
        'study': bool(manager and manager.account.ready and item.usable and not item.card and not jobs),
        'prompt': wording if managed else files.opening(item, request.GET.get('about', '')), 'direct_prompt': '' if managed else wording,
        'direct': direct, 'can_work': works.possible(item), 'variables': [row['name'] for row in keys.listed(item)] if tab == 'team' else [], 'working': works.possible(item) and any(agent.level == Agent.Level.WORKS for agent in departments),
        'tests_hint': next((row['command'] for row in (item.card or {}).get('commands', []) if 'test' in row['name'].lower() + row['command'].lower()), ''),
        'chosen_agent': previous.relay.steps[0]['agent'] if previous and previous.relay else previous.agent if previous else jobs[0].agent if jobs else '',
    })


@staff_member_required
def history(request, pk):
    """The branches and latest changes of a project. Where its server allows it, each change of the branch in use can be undone."""
    item = get_object_or_404(Project.objects.select_related('runner', 'history'), pk=pk)
    picture = getattr(item, 'history', None)
    can = item.changeable and item.enabled and item.available
    return render(request, 'runners/history.html', {
        'can': can, 'mine': undo.places(picture.data)[1] if picture and can else (), 'going': [row for kind in (item.undos, item.sends) for row in kind.exclude(state__in=['done', 'failed'])[:1]],
        'unsent': next((row['unsent'] for row in picture.data['branches'] if row['here'] and row['name'] == picture.data['branch']), 0) if picture else 0,
        'tabs': tabs.of_project(item, 'history'),
        'project': item, 'picture': picture, 'data': picture and picture.data, 'needed': HISTORY_SINCE,
        **({'branches': git_history.branches(picture.data), 'timeline': git_history.timeline(picture.data)} if picture else {})})


@staff_member_required
@require_POST
def request_job(request, pk):
    """Queue a card or a written question for an agent whose account is ready on this project's server."""
    item = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    number = request.POST.get('agent', '')
    agent = ready_agents(item).filter(pk=number).first() if number.isascii() and number.isdigit() else None
    if request.POST.get('kind') == Job.Kind.CARD and not number:
        agent = item.agents.select_related('account').filter(post=Agent.Post.MANAGER, account__ready=True).first()
    prompt = request.POST.get('prompt', '').replace('\x00', '').strip()
    kind = request.POST.get('kind')
    if kind == 'relay':
        return request_relay(request, item, prompt)
    if kind not in (Job.Kind.CARD, Job.Kind.ASK) or not agent or not item.usable:
        messages.error(request, 'That project or that agent is not available right now.')
    elif kind == Job.Kind.ASK and not 0 < len(prompt) <= 8000:
        messages.error(request, 'Write the request (8000 characters at most).')
    else:
        user = request.user.get_username()
        try:
            if kind == Job.Kind.ASK:
                shown = pictures.read(request.FILES.getlist('pictures'))
                if shown and not item.runner.talks:
                    raise desk.Refused('The program on this server is too old for pictures. Update it first.')
                return redirect('runners:relay', key=desk.open_request(item, prompt, user, shown=shown, to={**relays.snapshot(agent), 'part': 'direct'}).pk)
            with transaction.atomic():
                created = Job.objects.create(project=item, kind=kind, requested_by=user, **relays.snapshot(agent))
            return redirect('runners:job', key=created.pk)
        except IntegrityError:
            messages.error(request, 'Its summary is already on the way.')
        except (PhotoError, desk.Refused) as error:
            messages.error(request, str(error))
    return redirect('runners:project', pk=pk)


def request_relay(request, item, prompt):
    """Start several agents in turns, in the order the owner chose."""
    ready = {str(agent.pk): agent for agent in ready_agents(item)}
    chosen = [request.POST.get(f'step{number}', '') for number in range(1, relays.MAX_STEPS + 1)]
    chosen = [value for value in chosen if value]
    top = request.POST.get('max_tokens', '')
    problem = ('That project is not available right now.' if not item.usable else
               'The program on this server is too old for agents in turns. Update it first.' if not item.runner.relays else
               'Choose at least two agents.' if len(chosen) < 2 else
               'One of those agents is not available right now.' if any(value not in ready for value in chosen) else
               'Write the request (8000 characters at most).' if not 0 < len(prompt) <= 8000 else
               'Choose one of the maximums.' if top not in map(str, relays.BUDGETS) else '')
    if not problem:
        created = relays.create(item, [ready[value] for value in chosen], prompt, request.user.get_username(), int(top), request.POST.get('review') == 'on')
        return redirect('runners:relay', key=created.pk)
    messages.error(request, problem)
    return redirect('runners:project', pk=item.pk)


def fix_url(job):
    """Where a failure is solved, when it is on this site."""
    page, _, tab = (job.fix[2] if job.fix else '').partition('?')
    return reverse('runners:' + page) + (tab and '?' + tab) if page else ''


@staff_member_required
def relay(request, key):
    """A thread: everything that was said and done about one request, and the box to go on with it."""
    item = get_object_or_404(Relay.objects.select_related('project__runner', 'goal'), pk=key)
    mark_read(relay=item)
    return render(request, 'runners/relay.html', {
        **threads.context(request, item), 'review': next_review(item.last) if item.state != 'done' else None, 'fix_url': fix_url(item.last)})


@staff_member_required
def picture(request, pk):
    """A picture of a thread. Only for who is signed in, and only as a picture."""
    found = get_object_or_404(Picture, pk=pk)
    return HttpResponse(bytes(found.data), content_type='image/jpeg', headers={
        'Cache-Control': 'private, max-age=31536000, immutable', 'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'"})


@staff_member_required
@require_POST
def continue_relay(request, key):
    get_object_or_404(Relay, pk=key)
    if problem := relays.resume(key):
        messages.error(request, problem)
    return back(request, 'runners:relay', key)


@staff_member_required
@require_POST
def end_relay(request, key):
    item = get_object_or_404(Relay, pk=key)
    # What was already changed still waits for the owner.
    Relay.objects.filter(pk=key).exclude(jobs__state__in=Job.OPEN).update(ended=True, hold=Relay.Hold.CHANGE if works.waiting(item) else '')
    return back(request, 'runners:relay', key)


@staff_member_required
def job(request, key):
    item = get_object_or_404(Job.objects.select_related('project__runner'), pk=key)
    mark_read(pk=key)
    return render(request, 'runners/job.html', {
        'job': item, 'project': item.project, 'events': item.events.all(),
        'fix_url': fix_url(item), 'review': next_review(item) if item.kind == Job.Kind.CARD else None,
    })


@staff_member_required
@require_POST
def read(request, key):
    """An answer was opened inside a list, without going to its page."""
    item = get_object_or_404(Job, pk=key)
    mark_read(**({'relay': item.relay_id} if item.relay_id else {'pk': key}))
    return HttpResponse(status=204)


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
        if accepted and item.project.jobs.filter(kind=Job.Kind.CARD, accepted=True, created__gt=item.created).exists():
            Job.objects.filter(pk=key, accepted=None).update(accepted=False)
            messages.error(request, 'You already saved a newer summary, so it was kept and this one was discarded.')
            return back(request, 'runners:project', item.project_id)
        if Job.objects.filter(pk=key, kind=Job.Kind.CARD, state=Job.State.DONE, accepted=None).update(accepted=accepted):
            if accepted:
                Project.objects.filter(pk=item.project_id).update(
                    card=item.result, card_commit=item.commit, card_at=timezone.now())
            messages.success(request, 'Summary saved.' if accepted else 'Summary discarded.')
    return back(request, 'runners:project', item.project_id)
