"""Where the owner talks to a project: its manager, its departments and what they ask."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from . import budgets, desk, notebook
from .agent_views import name_taken
from .models import Account, Agent, Entry, Job, Project, Relay
from .prices import dollars
from .relays import BUDGETS
from .roles import DEPARTMENTS, MANAGER, model_for
from .settings_views import note
from .tabs import project_page


def written(request, name, limit=4000):
    return request.POST.get(name, '').replace('\x00', '').strip()[:limit]


def show(request, problem, *address):
    if problem:
        messages.error(request, problem)
    return redirect(*address)


@staff_member_required
@require_POST
def set_up(request, pk):
    """Give the project a manager and its first department. The rest is hired when the work needs it."""
    project = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    number = request.POST.get('account', '')
    account = Account.objects.filter(runner=project.runner_id, pk=number).first() if number.isascii() and number.isdigit() else None
    if not account:
        return show(request, 'Choose an account.', 'runners:project', pk)
    added = []
    for post, role in ((Agent.Post.MANAGER, MANAGER), *((Agent.Post.HEAD, role) for role in DEPARTMENTS.values())):
        if (post == Agent.Post.MANAGER and desk.manager_of(project)) or name_taken(role.title, project):
            continue
        Agent.objects.create(project=project, post=post, name=role.title, purpose=role.purpose, account=account, effort=role.effort,
                             model=model_for(role, account), instructions=role.instructions)
        added.append(role.title)
    if added:
        note(request, f'{project.title} now has: {", ".join(added)}.')
    return show(request, '' if added else 'They are already there.', 'runners:project', pk)


@staff_member_required
@require_POST
def talk(request, pk):
    """A new request for the manager."""
    project = get_object_or_404(Project.objects.select_related('runner'), pk=pk)
    text, manager = written(request, 'prompt', 8001), desk.manager_of(project)
    problem = ('Write what you need (8000 characters at most).' if not 0 < len(text) <= 8000 else
               'That project is not available right now.' if not project.usable or not manager else
               'The program on this server is too old for a project manager. Update it first.' if not project.runner.manages else
               f'The {manager.account.name} account is not connected.' if not manager.account.ready else '')
    if not problem:
        try:
            number = request.POST.get('goal', '')
            goal = project.goals.filter(pk=number).first() if number.isascii() and number.isdigit() and len(number) < 10 else None
            return redirect('runners:relay', key=desk.open_request(project, text, request.user.get_username(), goal).pk)
        except IntegrityError:
            problem = 'This project already has work in progress. Add your comment to it, or wait until it ends.'
    return show(request, problem, 'runners:project', pk)


@staff_member_required
@require_POST
def answer(request, pk):
    """The owner picks an option or answers in their own words."""
    entry = get_object_or_404(Entry, pk=pk, kind=Entry.Kind.QUESTION)
    text = written(request, 'option', 600) or written(request, 'answer')
    problem = desk.answer(pk, text) if text else 'Choose an option or write your answer.'
    return show(request, problem, 'runners:relay', entry.relay_id) if entry.relay_id else show(request, problem, 'runners:questions')


@staff_member_required
@require_POST
def comment(request, key):
    """Something to add while they work. They read it between one step and the next."""
    relay, text = get_object_or_404(Relay, pk=key, managed=True), written(request, 'text')
    problem = '' if text else 'Write your comment first.'
    if text and relay.hold == Relay.Hold.PLAN:
        problem = desk.revise(key, text, request.user.get_username())
    elif text and relay.state in ('done', 'stopped'):
        problem = 'That request has already ended. Send a new one.'
    elif text:
        desk.comment(relay, text, request.user.get_username())
    return show(request, problem, 'runners:relay', key)


@staff_member_required
@require_POST
def limits(request, pk):
    """How far the departments may go without asking."""
    project, top = get_object_or_404(Project, pk=pk), request.POST.get('budget', '')
    if top not in map(str, BUDGETS):
        return show(request, 'Choose one of the maximums.', project_page(pk, 'team'))
    ask = request.POST.get('ask_first') == 'on'
    Project.objects.filter(pk=pk).update(budget=int(top), ask_first=ask)
    note(request, f'{project.title}: up to {int(top):,} tokens per request, {"asks before hiring" if ask else "hires without asking"}.')
    return redirect(project_page(pk, 'team'))


@staff_member_required
@require_POST
def budget(request, pk):
    """What the project may spend each week, or a bit more for this week only."""
    project, page = get_object_or_404(Project, pk=pk), project_page(pk, 'overview') + '#budget'
    action, words = request.POST.get('do', ''), request.POST.get('amount', '').strip()
    value = budgets.amount(words)
    if action == 'back' and project.weekly:
        with transaction.atomic():
            budgets.give(pk, 0)
            note(request, f'{project.title}: nothing extra for this week.')
    elif action == 'extra' and value and project.weekly:
        with transaction.atomic():
            budgets.give(pk, value)
            note(request, f'{project.title}: {dollars(value)} more, only for this week.')
    elif action == 'each' and (value or not words):
        with transaction.atomic():
            Project.objects.filter(pk=pk).update(weekly=value, **({} if value else {'extra': 0, 'extra_week': None}))
            note(request, f'{project.title}: {f"{dollars(value)} each week" if value else "no weekly budget"}.')
    else:
        messages.error(request, 'Set the weekly budget first.' if action == 'extra' and not project.weekly else 'Write an amount such as 500k or 1.5M.')
    return redirect(page)


@staff_member_required
@require_POST
def forget(request, pk):
    """Take one line out of the notebook. A question of a request in progress stays with it."""
    entry = get_object_or_404(notebook.decisions(get_object_or_404(Project, entries=pk)), pk=pk)
    if entry.relay_id and Job.objects.filter(relay=entry.relay_id, state__in=Job.OPEN).exists():
        return show(request, 'That request is still in progress. Try when it ends.', 'runners:project', entry.project_id)
    with transaction.atomic():
        entry.delete()
        note(request, f'Removed from the notebook of {entry.project.title}: {entry.text[:120]}')
    return redirect('runners:decisions' if request.POST.get('next') == 'decisions' else project_page(entry.project_id, 'knowledge'))
