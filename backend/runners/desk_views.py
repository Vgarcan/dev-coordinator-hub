"""Where the owner talks to a project: its manager, its departments and what they ask."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from . import budgets, desk, notebook, pictures
from .agent_views import name_taken
from .faces import PhotoError
from .models import Account, Agent, Entry, Job, Project, Relay
from .prices import dollars
from .relays import BUDGETS
from .roles import DEPARTMENTS, MANAGER, model_for
from .settings_views import note
from .tabs import project_page
from .views import back


def written(request, name, limit=4000):
    return request.POST.get(name, '').replace('\x00', '').strip()[:limit]


def sent(request, project):
    """The pictures of a message, made ready to keep."""
    found = pictures.read(request.FILES.getlist('pictures'))
    if found and not project.runner.talks:
        raise desk.Refused('The program on this server is too old for pictures. Update it first.')
    return found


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
        number = request.POST.get('goal', '')
        goal = project.goals.filter(pk=number).first() if number.isascii() and number.isdigit() and len(number) < 10 else None
        try:
            return redirect('runners:relay', key=desk.open_request(project, text, request.user.get_username(), goal, sent(request, project)).pk)
        except (PhotoError, desk.Refused) as error:
            problem = str(error)
    return show(request, problem, 'runners:project', pk)


@staff_member_required
@require_POST
def answer(request, pk):
    """The owner picks an option or answers in their own words."""
    entry = get_object_or_404(Entry.objects.select_related('project__runner'), pk=pk, kind=Entry.Kind.QUESTION)
    text = written(request, 'option', 600) or written(request, 'answer')
    problem = '' if text else 'Choose an option or write your answer.'
    if text:
        try:
            desk.answer(pk, text, sent(request, entry.project) if entry.relay_id else ())
        except (PhotoError, desk.Refused) as error:
            problem = str(error)
    return show(request, problem, 'runners:relay', entry.relay_id) if entry.relay_id else show(request, problem, 'runners:questions')


@staff_member_required
@require_POST
def reply(request, key):
    """Write in a thread, at any time. See desk.reply for who reads it."""
    relay, text = get_object_or_404(Relay.objects.select_related('project__runner'), pk=key), written(request, 'text')
    problem = ''
    try:
        shown = sent(request, relay.project)
        if text or shown:
            desk.reply(key, text or 'Look at this.', request.user.get_username(), request.POST.get('to', ''), shown)
        else:
            problem = 'Write something first.'
    except (PhotoError, desk.Refused) as error:
        problem = str(error)
    if problem:
        messages.error(request, problem)
    return back(request, 'runners:relay', key)


@staff_member_required
@require_POST
def limits(request, pk):
    """How far the departments may go without asking."""
    project, top = get_object_or_404(Project, pk=pk), request.POST.get('budget', '')
    if top not in map(str, BUDGETS):
        return show(request, 'Choose one of the maximums.', project_page(pk, 'team'))
    ask, tests = request.POST.get('ask_first') == 'on', ' '.join(written(request, 'test_command', 201).split())
    if len(tests) > 200 or not tests.isprintable():
        return show(request, 'Write the test command in one line of 200 characters at most.', project_page(pk, 'team'))
    Project.objects.filter(pk=pk).update(budget=int(top), ask_first=ask, test_command=tests)
    note(request, f'{project.title}: up to {int(top):,} tokens per request, {"asks before hiring" if ask else "hires without asking"}, '
                  f'{f"tests with {tests}" if tests else "no test command"}.')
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
