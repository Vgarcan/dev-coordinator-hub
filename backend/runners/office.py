"""What the workspace shows about the real work: projects, jobs, answers and activity. What needs the owner is in needs.py."""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from . import goals, spending
from .glossary import rows
from .models import Account, Agent, Change, Goal, Job, Project, Relay, Runner
from .notebook import ANSWERED
from .prices import dollars

# Key, words, icon and address of each module. The key also picks its count in the dashboard.
MODULES = (
    ('deliver', 'Delivery', (('tasks', 'Work items', 'list', 'dashboard:tasks'), ('board', 'Board', 'kanban', 'dashboard:tasks'),
                            ('projects', 'Projects', 'folder-git', 'runners:index'))),
    ('team', 'Coordination', (('conversations', 'Threads', 'chat', 'dashboard:conversations'),
                              ('agents', 'Agents', 'users', 'runners:agents'), ('questions', 'Questions', 'question', 'runners:questions'))),
    ('plan', 'Planning', (('goals', 'Goals', 'target', 'runners:goals'), ('decisions', 'Decisions', 'check-circle', 'runners:decisions'),
                          ('timeline', 'Timeline', 'calendar', 'runners:timeline'),
                          ('spending', 'Spending', 'coins', 'runners:spending'))),
)
SUMMARIES = Q(kind=Job.Kind.CARD, state=Job.State.DONE, accepted=None)
# What waits for the owner's decision: a proposed summary, or agents that paused after a note.
REVIEW = SUMMARIES | Q(state=Job.State.DONE, relay__hold__in=Relay.Hold.values)


def active_projects():
    return Project.objects.filter(enabled=True, available=True, runner__token_sha256__isnull=False).select_related('runner')


CHOSEN = 'chosen_project'  # In the session of the owner.


def active(value):
    value = str(value or '')
    return active_projects().filter(pk=value).first() if value.isascii() and value.isdigit() and len(value) < 10 else None


def chosen(request):
    """The project the owner is working on. Every screen that can be filtered starts with it, until they choose another or all."""
    return active(request.session.get(CHOSEN)) if hasattr(request, 'session') else None


def selected(request):
    """The project of this page: the one its address asks for, or the chosen one. An empty one in the address means all of them."""
    return active(request.GET['project']) if 'project' in request.GET else chosen(request)


def navigation(request):
    """Context for every page. Nothing is read from the database until a template uses it."""
    from .needs import Needs
    project, user = SimpleLazyObject(lambda: selected(request) or ''), getattr(request, 'user', None)
    return {'site_name': settings.SITE_NAME, 'module_groups': MODULES, 'terms': SimpleLazyObject(rows),
            'projects': SimpleLazyObject(lambda: list(active_projects())), 'selected_project': project,
            'chosen_project': SimpleLazyObject(lambda: chosen(request) or ''),
            'needs': SimpleLazyObject(lambda: Needs(chosen(request)) if user and user.is_staff else '')}


def scoped(project):
    """Jobs of one project, or of all of them, with what the cards need."""
    found = Job.objects.select_related('project__runner', 'relay')
    return found.filter(project=project) if project else found


def requests(project):
    """The same, with agents in turns as a single entry: the step they are at."""
    later = Job.objects.filter(relay=OuterRef('relay'), created__gt=OuterRef('created'))
    return scoped(project).filter(~Exists(later))


def week_total(jobs):
    """Requests that ran in the last seven days, their tokens, their cost and how many did not report them."""
    return jobs.order_by().filter(started__isnull=False, finished__gte=timezone.now() - timedelta(days=7)).aggregate(
        requests=Count('pk'), tokens=Sum(F('tokens_in') + F('tokens_out'), default=0), cost=Sum('cost', default=0), silent=Count('pk', filter=Q(tokens_in=None)))


def with_usage(agents, jobs):
    """Attach to each agent its requests, tokens and cost of the last seven days, and whether it is working now."""
    week, found = timezone.now() - timedelta(days=7), {}
    ran = Q(started__isnull=False, finished__gte=week)
    for row in jobs.order_by().filter(ran | Q(state=Job.State.RUNNING)).values('project', 'agent').annotate(
            requests=Count('pk', filter=ran), tokens=Sum(F('tokens_in') + F('tokens_out')), cost=Sum('cost'),
            running=Count('pk', filter=Q(state=Job.State.RUNNING))):
        for key in ((row['project'], row['agent']), (None, row['agent'])):
            total = found.setdefault(key, {'requests': 0, 'tokens': 0, 'cost': 0, 'running': 0})
            for name in total:
                total[name] += row[name] or 0
    agents = list(agents)
    for agent in agents:
        agent.week = found.get((agent.project_id, agent.name), {})
    return agents


def waiting_relays(project=None):
    found = Relay.objects.exclude(hold='').filter(ended=False).select_related('project')
    return found.filter(project=project) if project else found



def unread(project=None):
    """Answers the owner has not opened yet. One that comes with a change is counted as something to decide."""
    return requests(project).filter(ANSWERED, read=None).exclude(relay__hold=Relay.Hold.CHANGE)


def mark_read(**which):
    """The owner has this in front of them. What is still being written does not count."""
    Job.objects.filter(read=None, finished__isnull=False, **which).update(read=timezone.now())


def next_review(job):
    """The one to look at after this one. It goes back in time and then starts again, so that skipping one never blocks the rest."""
    found = requests(None).filter(REVIEW).exclude(pk=job.pk)
    if job.relay_id:
        found = found.exclude(relay=job.relay_id)
    return {'left': found.count(), 'job': found.filter(created__lt=job.created).first() or found.first()}


class Activity:
    """Jobs and settings in one list, newest first, read only as far as it is shown. Settings belong to no project."""

    def __init__(self, project=None):
        self.jobs = scoped(project).annotate(moment=Coalesce('finished', 'started', 'created')).order_by('-moment')
        self.changes = Change.objects.none() if project else Change.objects.all()

    def __len__(self):
        return self.jobs.count() + self.changes.count()

    def __getitem__(self, cut):
        found = [{'time': job.moment, 'title': f'{job.agent or job.account}: {job.said}', 'detail': job.title,
                  'where': job.project.title, 'url': job.url} for job in self.jobs[:cut.stop]]
        found += [{'time': change.created, 'title': 'Settings changed', 'detail': change.text, 'where': change.user, 'url': ''}
                  for change in self.changes[:cut.stop]]
        return sorted(found, key=lambda event: event['time'], reverse=True)[cut]


def team(project=None):
    """The agents that can work on a project: its own and the ones that help on every project of its server."""
    return Agent.objects.filter(Q(project=project) | Q(project=None, account__runner=project.runner_id)) if project else Agent.objects.all()


def tiles(project=None):
    """The short line under each module."""
    jobs, agents = requests(project), team(project).count()
    opened, review = jobs.filter(state__in=Job.OPEN).count(), jobs.filter(REVIEW).count()
    active, waiting, spent = active_projects().count(), goals.questions(project).count(), spending.week(scoped(project))
    threads, new = Relay.objects.filter(**({'project': project} if project else {})).count(), unread(project).count()
    look = new + waiting_relays(project).count()
    active_goals = Goal.objects.filter(state=Goal.State.ACTIVE, **({'project': project} if project else {'project__enabled': True})).count()
    return {
        'opened': opened, 'review': review, 'waiting': waiting, 'unread': new,
        'tasks': f'{opened} in progress' if opened else f'{jobs.count():,} in total',
        'board': f'{review:,} to review' if review else 'Everything by status',
        'projects': project.title if project else f'{active} enabled',
        'conversations': f'{look:,} to look at' if look else f'{threads:,} conversation{"" if threads == 1 else "s"}',
        'agents': f'{agents} in your team',
        'questions': f'{waiting:,} for you' if waiting else 'Nothing to answer',
        'goals': f'{active_goals} in progress' if active_goals else 'What you want to reach',
        'decisions': 'What was agreed', 'timeline': 'Branches and changes',
        'spending': f'{dollars(spent)} in 7 days' if spent else 'Where the work goes',
    }


def next_step():
    """The first thing missing before the first request, or nothing."""
    settings_page = reverse('runners:settings')
    if not Runner.objects.exclude(token_sha256=None).exists():
        return 'Connect the server that holds your code.', 'Connect server', settings_page + '?tab=servers'
    if not Account.objects.filter(ready=True).exists():
        return 'Connect your Claude or ChatGPT account.', 'Connect account', settings_page + '?tab=accounts'
    if not active_projects().exists():
        return 'Enable the first project your agents may read.', 'Enable project', settings_page + '?tab=projects'
    if not Agent.objects.exists():
        return 'Create your first agent.', 'Create agent', reverse('runners:agent-new')
    return None
