"""The board of each project: what is going on, its goals, what it asks and what was decided."""
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import desk, git_history, goals, lists, tabs
from .desk_views import show, written
from .models import Criterion, Entry, Goal, History, Job, Project
from .office import active_projects, requests, selected


def chosen(request):
    """The project picked in the cockpit, or every enabled one."""
    project = selected(request)
    return [project] if project else list(active_projects())


@staff_member_required
def board(request):
    rows = [{'project': project, 'goals': list(goals.of(project)), 'waiting': goals.questions(project).count(),
             'job': Job.objects.select_related('relay__goal').filter(project=project, state__in=Job.OPEN).first()} for project in chosen(request)]
    for row in rows:
        row['last'] = row['job'] and row['job'].events.last()
        row['closed'] = [goal for goal in row['goals'] if goal.state in (Goal.State.DONE, Goal.State.DROPPED)]
        row['goals'] = [goal for goal in row['goals'] if goal not in row['closed']]
    return render(request, 'runners/goals.html', {'rows': rows, 'open_job': any(row['job'] for row in rows)})


@staff_member_required
def goal(request, pk):
    item = get_object_or_404(Goal.objects.select_related('project__runner').prefetch_related('criteria'), pk=pk)
    manager = desk.manager_of(item.project)
    return render(request, 'runners/goal.html', {
        'goal': item, 'project': item.project, 'jobs': requests(item.project).filter(relay__goal=item)[:10], 'states': Goal.State.choices,
        'can_ask': bool(manager and manager.account.ready and item.project.usable and item.project.runner.manages),
        'busy': item.project.jobs.filter(state__in=Job.OPEN).exists(), 'full': item.total >= goals.CRITERIA})


def read(request, project):
    title, why = ' '.join(written(request, 'title', 161).split()), written(request, 'why', 2000)
    return title, why, '' if 0 < len(title) <= 160 else 'Give the goal a title (160 characters at most).'


@staff_member_required
@require_POST
def add(request, pk):
    project = get_object_or_404(Project, pk=pk)
    title, why, problem = read(request, project)
    if not problem and project.goals.count() >= goals.LIMIT:
        problem = f'A project can have {goals.LIMIT} goals. Remove one first.'
    if problem:
        return show(request, problem, 'runners:goals')
    last = project.goals.aggregate(last=Max('position'))['last'] or 0
    item = Goal.objects.create(project=project, title=title, why=why, position=last + 1)
    if not goals.fill(item, written(request, 'criteria', 6000).splitlines()):
        messages.error(request, f'Only the first {goals.CRITERIA} criteria were kept.')
    return redirect('runners:goal', pk=item.pk)


@staff_member_required
@require_POST
def save(request, pk):
    item = get_object_or_404(Goal, pk=pk)
    title, why, problem = read(request, item.project)
    if not problem:
        Goal.objects.filter(pk=pk).update(title=title, why=why)
    return show(request, problem, 'runners:goal', pk)


@staff_member_required
@require_POST
def move(request, pk):
    """Change its state, or put it before the previous one."""
    item, state = get_object_or_404(Goal, pk=pk), request.POST.get('state', '')
    if state == 'earlier':
        before = item.project.goals.filter(state=item.state).filter(Q(position__lt=item.position) | Q(position=item.position, pk__lt=pk)).last()
        if before:
            Goal.objects.filter(pk=pk).update(position=before.position)
            Goal.objects.filter(pk=before.pk).update(position=item.position if item.position > before.position else before.position + 1)
        return redirect('runners:goal', pk=pk)
    if state not in Goal.State.values:
        return show(request, 'Choose a state.', 'runners:goal', pk)
    if state == Goal.State.DONE and item.criteria.filter(met=None).exists():
        return show(request, 'Some criteria are not met yet. Mark them or remove them first.', 'runners:goal', pk)
    Goal.objects.filter(pk=pk).update(state=state, finished=timezone.now() if state == Goal.State.DONE else None)
    return redirect('runners:goal', pk=pk)


@staff_member_required
@require_POST
def remove(request, pk):
    item = get_object_or_404(Goal, pk=pk)
    item.delete()  # Its requests and their answers stay.
    messages.success(request, f'Goal removed: {item.title}')
    return redirect('runners:goals')


@staff_member_required
@require_POST
def criteria(request, pk):
    item = get_object_or_404(Goal, pk=pk)
    text = written(request, 'text', 6000)
    problem = 'Write the criterion first.' if not text else '' if goals.fill(item, text.splitlines()) else f'A goal can have {goals.CRITERIA} criteria.'
    return show(request, problem, 'runners:goal', pk)


@staff_member_required
@require_POST
def mark(request, pk):
    """The owner says that a criterion is met, that it is not, or takes it out."""
    item = get_object_or_404(Criterion, pk=pk)
    if request.POST.get('action') == 'remove':
        item.delete()
    else:
        Criterion.objects.filter(pk=pk).update(met=None if item.met else timezone.now())
        if item.met:  # Something is missing again.
            Goal.objects.filter(pk=item.goal_id, state=Goal.State.DONE).update(state=Goal.State.ACTIVE, finished=None)
    return redirect('runners:goal', pk=item.goal_id)


@staff_member_required
def questions(request):
    """What waits and what was answered, in two tabs. An address with `question` opens the page that has it."""
    project, query, asked = selected(request), lists.words(request), lists.number(request, 'question')
    waiting = goals.questions(project)
    answered = Entry.objects.select_related('project').filter(kind=Entry.Kind.QUESTION).exclude(answer='').order_by('-answered')
    answered = answered.filter(project=project) if project else answered
    titles = {'waiting': f'Waiting ({waiting.count():,})', 'answered': f'Answered ({answered.count():,})'}
    tab = tabs.chosen(request, titles)
    found = waiting if tab == 'waiting' else answered
    if query:
        found = found.filter(Q(text__icontains=query) | Q(answer__icontains=query) | Q(project__key__icontains=query))
    wanted = waiting.filter(pk=asked).first() if asked and tab == 'waiting' else None
    return render(request, 'runners/questions.html', {
        'tab': tab, 'tabs': tabs.row(request.path, titles, tab, project=project and project.pk), 'search': query,
        'page': lists.page(request, found, 10 if tab == 'waiting' else 20, wanted and found.filter(created__gt=wanted.created).count())})


@staff_member_required
def decisions(request):
    project = selected(request)
    found = Entry.objects.select_related('project').filter(kind=Entry.Kind.DECISION, relay=None)
    found, query = found.filter(project=project) if project else found, lists.words(request)
    if query:
        found = found.filter(Q(text__icontains=query) | Q(author__icontains=query) | Q(project__key__icontains=query))
    return render(request, 'runners/decisions.html', {'page': lists.page(request, found), 'search': query})


@staff_member_required
@require_POST
def decide(request):
    """The owner writes a decision down. Every agent of the project will respect it."""
    number, text = request.POST.get('project', ''), written(request, 'text', 600)
    project = get_object_or_404(Project, pk=int(number) if number.isascii() and number.isdigit() else 0)
    if text:
        Entry.objects.create(project=project, kind=Entry.Kind.DECISION, author=request.user.get_username(), text=text)
    return show(request, '' if text else 'Write the decision first.', 'runners:decisions')


@staff_member_required
def timeline(request):
    """The history of the chosen project, or the list to choose one."""
    projects = chosen(request)
    if len(projects) == 1:
        return redirect('runners:history', pk=projects[0].pk)
    pictures = {item.project_id: item for item in History.objects.filter(project__in=projects)}
    return render(request, 'runners/timeline.html', {'rows': [
        {'project': project, 'picture': pictures.get(project.pk), 'open': len(git_history.branches(pictures[project.pk].data)['open']) if project.pk in pictures else 0}
        for project in projects]})
