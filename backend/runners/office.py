"""What the workspace shows about the real work: projects, jobs, answers, activity and what needs the owner."""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from . import budgets, copies, goals, spending
from .glossary import FIXES, rows
from .models import Account, Agent, Change, Goal, Job, Project, Relay, Runner
from .prices import dollars

# Key, words, icon and address of each module. The key also picks its count in the cockpit.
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
REVIEW = SUMMARIES | Q(state=Job.State.DONE, relay__hold__in=[hold for hold in Relay.Hold.values if hold != Relay.Hold.QUEUE])


def active_projects():
    return Project.objects.filter(enabled=True, available=True, runner__token_sha256__isnull=False).select_related('runner')


def selected(request):
    """The project chosen in the cockpit. It travels in the address, so links and the back button keep it."""
    value = request.GET.get('project', '')
    return active_projects().filter(pk=value).first() if value.isascii() and value.isdigit() and len(value) < 10 else None


def navigation(request):
    """Context for every page. Nothing is read from the database until a template uses it."""
    project = SimpleLazyObject(lambda: selected(request) or '')
    return {'site_name': settings.SITE_NAME, 'module_groups': MODULES, 'terms': SimpleLazyObject(rows),
            'projects': SimpleLazyObject(lambda: list(active_projects())), 'selected_project': project}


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
    found = Relay.objects.exclude(hold__in=['', Relay.Hold.QUEUE]).filter(ended=False).select_related('project')
    return found.filter(project=project) if project else found


def decisions_pending(project=None):
    """What waits for the owner's word, and how many of each fit in the cockpit."""
    return ((scoped(project).filter(SUMMARIES), 5), (waiting_relays(project), 5), (goals.questions(project).filter(relay=None), 3))


def beyond(project=None):
    """How many of those the cockpit leaves out."""
    return sum(max(0, found.count() - shown) for found, shown in decisions_pending(project))


def next_review(job):
    """The one to look at after this one. It goes back in time and then starts again, so that skipping one never blocks the rest."""
    found = requests(None).filter(REVIEW).exclude(pk=job.pk)
    if job.relay_id:
        found = found.exclude(relay=job.relay_id)
    return {'left': found.count(), 'job': found.filter(created__lt=job.created).first() or found.first()}


def attention(project=None):
    """Things only the owner can solve, most important first."""
    found = []

    def add(state, title, text, action, url, who='', where=None):
        found.append({'state': state, 'title': title, 'text': text, 'action': action, 'url': url, 'who': who, 'project': where})

    settings_page, updates = reverse('runners:settings'), []
    for runner in Runner.objects.exclude(token_sha256=None):
        if runner.last_seen and not runner.online:
            add('failed', f'{runner.name} is not responding', 'It may be off or without internet. Requests will wait.', 'See server', settings_page + '?tab=servers')
        elif runner.outdated:
            add('blocked', f'{runner.name} needs an update', 'Until then it cannot receive requests.', 'How to do it', settings_page + '?tab=servers')
        elif runner.paused:
            add('blocked', f'{runner.name} is paused', 'It will start nothing new until you remove the pause.', 'See server', settings_page + '?tab=servers')
        elif runner.online:
            # Accounts have their own notice below.
            for check in [item for item in runner.problems if not item['name'].startswith('Account ')][:1]:
                add('blocked', f'Check {runner.name}', check['name'], 'See server', settings_page + '?tab=servers')
            updates += [(runner, row) for row in runner.programs if row['newer']]
    summaries, relays, questions = (found[:shown] for found, shown in decisions_pending(project))
    for job in summaries:
        add('review', f'Summary of {job.project.title} ready', 'Read it and decide whether to save it.', 'Review', reverse('runners:job', args=[job.pk]))
    for relay in relays:
        question = relay.question
        title, text, action = (
            (f'{question.author} asks you about {relay.project.title}', question.text, 'Answer') if question else
            (f'{relay.last.agent} on {relay.project.title} wants to hire {" and ".join(step["agent"] for step in relay.plan)}', 'It needs your permission.', 'Decide')
            if relay.plan else (f'Agents on {relay.project.title} are waiting for you', relay.get_hold_display(), 'Read and decide'))
        add('waiting_approval', title, text, action, reverse('runners:relay', args=[relay.pk]) + '#decide',
            question.author if question else relay.last.agent, relay.project_id)
    for question in questions:
        add('waiting_approval', f'{question.project.title} needs a decision from you', question.text, 'Answer', reverse('runners:questions') + f'?question={question.pk}#question-{question.pk}')
    for account in Account.objects.filter(ready=False, runner__token_sha256__isnull=False).prefetch_related('agents'):
        names = [agent.name for agent in account.agents.all()]
        if names and not account.signing_in:
            add('auth_required', f'Connect the {account.name} account', f'Used by {" and ".join(names[:2])}.',
                'Connect', settings_page + '?tab=accounts')
    for account in Account.objects.filter(Q(max_session__isnull=False) | Q(max_week__isnull=False), ready=True,
                                          runner__token_sha256__isnull=False):
        if account.waiting:
            add('blocked', f'Requests for {account.name} are waiting', account.waiting, 'See limits', settings_page + '?tab=accounts')
    for row in budgets.of(active_projects().filter(weekly__isnull=False, **({'pk': project.pk} if project else {}))).values():
        if row['over']:
            add('blocked', f'{row["project"].title} has used its budget of this week', f'{dollars(row["spent"])} of {dollars(row["top"])}. New work waits until {row["renews"]}.',
                'See budget', reverse('runners:project', args=[row['project'].pk]) + '#budget')
    if copies.late(copied := copies.latest()):
        add('blocked', 'The daily copy has stopped', f'The last copy of Office is from {copied:%-d %b}.', 'See copies', settings_page + '?tab=copies')
    latest = {}
    for job in scoped(project).filter(created__gte=timezone.now() - timedelta(days=2)).order_by('created'):
        latest[job.project_id] = job
    for job in latest.values():
        if job.state == Job.State.FAILED and not (job.relay_id and job.relay.ended):
            add('failed', f'The request on {job.project.title} failed', FIXES[job.error][0], 'What to do', job.url)
    for runner, row in updates:  # It can always wait, so it goes last.
        add('ready', f'{row["title"]} {row["newer"]} is available', f'Agents on {runner.name} use {row["version"]}. Nothing changes until you update it.',
            'How to update', settings_page + f'?tab=servers#programs-{runner.pk}')
    return found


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


def tiles(project=None):
    """The short line under each module."""
    jobs, agents = requests(project), Agent.objects.count()
    opened, review = jobs.filter(state__in=Job.OPEN).count(), jobs.filter(REVIEW).count()
    active, waiting, spent = active_projects().count(), goals.questions(project).count(), spending.week(scoped(project))
    active_goals = Goal.objects.filter(state=Goal.State.ACTIVE, **({'project': project} if project else {'project__enabled': True})).count()
    return {
        'opened': opened, 'review': review, 'waiting': waiting,
        'tasks': f'{opened} in progress' if opened else f'{jobs.count():,} in total',
        'board': f'{review:,} to review' if review else 'Everything by status',
        'projects': f'{active} enabled',
        'conversations': f'{jobs.filter(Q(kind=Job.Kind.ASK) | Q(result__action='answer'), state=Job.State.DONE).count():,} to read',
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
