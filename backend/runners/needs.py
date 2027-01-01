"""What waits for the owner, and the trail that leads to it: a number on the button, on the tab and a mark on the thing itself.

Each number says how many things wait inside that place, so following them always ends at something to solve. The same
thing can wait in several places, such as a request in Work items, in Threads and in its project: solving it clears all. The dashboard
counts it once. What can wait, such as a newer program, is listed but never counted.
"""
from collections import Counter
from datetime import timedelta

from django.db.models import Count, Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property

from . import budgets, copies, goals
from .glossary import FIXES
from .models import Account, Job, Project, Relay, Runner, Send, Undo
from .office import SUMMARIES, active_projects, scoped, unread, waiting_relays
from .prices import dollars


def undecided(kind, project=None):
    """What a server worked out and nobody has decided yet: going back, or sending to GitHub."""
    found = kind.objects.filter(state=kind.State.SEEN, project__enabled=True, project__available=True).select_related('project')
    return found.filter(project=project) if project else found


def failures(project=None):
    """The last request of a project, when it failed in the last two days and the owner has not opened it."""
    later = Job.objects.filter(project=OuterRef('project'), created__gt=OuterRef('created'))
    return scoped(project).filter(~Exists(later), state=Job.State.FAILED, read=None, created__gte=timezone.now() - timedelta(days=2)).exclude(relay__ended=True)


class Needs:
    """Read once for each page. `spots` has the numbers and `rows` the list of the dashboard, the most important first."""

    def __init__(self, project=None):
        self.project = project

    @cached_property
    def pending(self):
        """What waits for the owner's word: where it is counted, how many rows fit in the dashboard, the query and how each one is told."""
        return (('review', 5, scoped(self.project).filter(SUMMARIES), self._summary), ('review', 5, waiting_relays(self.project), self._relay),
                ('questions', 3, goals.questions(self.project).filter(relay=None), self._question), ('history', 3, undecided(Undo, self.project), self._undo),
                ('history', 3, undecided(Send, self.project), self._send),
                ('threads', 3, unread(self.project), self._answer))

    @cached_property
    def queued(self):
        """Who has work in the queue. A limit the owner chose only needs them when something waits for it."""
        found = Job.objects.filter(state=Job.State.QUEUED).values_list('project', 'project__runner', 'account')
        return {key for project, runner, account in found for key in (('project', project), ('runner', runner), ('account', runner, account))}

    @cached_property
    def servers(self):
        found, page = [], reverse('runners:settings') + '?tab=servers'
        for runner in Runner.objects.exclude(token_sha256=None):
            place = {'url': page, 'spot': 'servers', 'thing': runner}
            if runner.last_seen and not runner.online:
                found.append(row('failed', f'{runner.name} is not responding', 'It may be off or without internet. Requests will wait.', 'See server', **place))
            elif runner.outdated:
                found.append(row('blocked', f'{runner.name} needs an update', 'Until then it cannot receive requests.', 'How to do it', **place))
            elif runner.paused:
                found.append(row('blocked', f'{runner.name} is paused', 'It will start nothing new until you remove the pause.', 'See server',
                                 quiet=('runner', runner.pk) not in self.queued, **place))
            elif runner.online:
                # Accounts have their own notice.
                for check in [item for item in runner.problems if not item['name'].startswith('Account ')][:1]:
                    found.append(row('blocked', f'Check {runner.name}', check['name'], 'See server', **place))
                for item in runner.programs:
                    if item['newer']:
                        found.append(row('ready', f'{item["title"]} {item["newer"]} is available',
                                         f'Agents on {runner.name} use {item["version"]}. Nothing changes until you update it.', 'How to update',
                                         f'{page}#programs-{runner.pk}', 'servers', quiet=True))
        return found

    @cached_property
    def rest(self):
        """Accounts, budgets, copies and failures."""
        found, page = [], reverse('runners:settings')
        place = {'url': page + '?tab=accounts', 'spot': 'accounts'}
        for account in Account.objects.filter(ready=False, runner__token_sha256__isnull=False).prefetch_related('agents'):
            names = [agent.name for agent in account.agents.all()]
            if names and not account.signing_in:
                found.append(row('auth_required', f'Connect the {account.name} account', f'Used by {" and ".join(names[:2])}.', 'Connect', thing=account, **place))
        for account in Account.objects.filter(Q(max_session__isnull=False) | Q(max_week__isnull=False), ready=True, runner__token_sha256__isnull=False):
            if account.waiting:
                found.append(row('blocked', f'Requests for {account.name} are waiting', account.waiting, 'See limits', thing=account,
                                 quiet=('account', account.runner_id, account.name) not in self.queued, **place))
        for item in budgets.of(active_projects().filter(weekly__isnull=False, **({'pk': self.project.pk} if self.project else {}))).values():
            if item['over']:
                project = item['project']
                found.append(row('blocked', f'{project.title} has used its budget of this week',
                                 f'{dollars(item["spent"])} of {dollars(item["top"])}. New work waits until {item["renews"]}.', 'See budget',
                                 reverse('runners:project', args=[project.pk]) + '#budget', 'overview', project.pk, quiet=('project', project.pk) not in self.queued))
        if copies.late(copied := copies.latest()):
            found.append(row('blocked', 'The daily copy has stopped', f'The last copy of Office is from {copied:%-d %b}.', 'See copies', page + '?tab=copies', 'copies'))
        return found + [row('failed', f'The request on {job.project.title} failed', FIXES[job.error][0], 'What to do', job.url, 'failed', job.project_id, thing=job)
                        for job in failures(self.project)]

    def _summary(self, job):
        return row('review', f'Summary of {job.project.title} ready', 'Read it and decide whether to save it.', 'Review',
                   reverse('runners:job', args=[job.pk]), 'review', job.project_id)

    def _relay(self, relay):
        question, work = relay.question, relay.works.first() if relay.hold == Relay.Hold.CHANGE else None
        who = question.author if question else work.job.agent if work and work.job else relay.last.agent
        title, text, action = (
            (f'{question.author} asks you about {relay.project.title}', question.text, 'Answer') if question else
            (f'{relay.last.agent} on {relay.project.title} wants to hire {" and ".join(step["agent"] for step in relay.plan)}', 'It needs your permission.', 'Decide')
            if relay.plan else (f'{who} changed {relay.project.title}', work.title, 'Look at it') if work else
            (f'Agents on {relay.project.title} are waiting for you', relay.get_hold_display(), 'Read and decide'))
        return row('waiting_approval', title, text, action, reverse('runners:relay', args=[relay.pk]) + '#decide', 'review', relay.project_id,
                   who=who, thing=relay)

    def _question(self, entry):
        return row('waiting_approval', f'{entry.project.title} needs a decision from you', entry.text, 'Answer',
                   reverse('runners:questions') + f'?question={entry.pk}#question-{entry.pk}', 'questions', entry.project_id)

    def _undo(self, item):
        return row('waiting_approval', f'Going back in {item.project.title} waits for you', item.title, 'Decide', item.url, 'history', item.project_id)

    def _send(self, item):
        return row('waiting_approval', f'Sending {item.project.title} to GitHub waits for you', item.title, 'Decide', item.url, 'history', item.project_id)

    def _answer(self, job):
        return row('review', f'{job.agent or "An agent"} answered about {job.project.title}', job.title, 'Read', job.url, 'threads', job.project_id, who=job.agent)

    @cached_property
    def words(self):
        """The rows that wait for the owner's word."""
        return [tell(item) for _, shown, found, tell in self.pending for item in found[:shown]]

    @cached_property
    def rows(self):
        urgent = [item for item in self.servers if item['state'] != 'ready']
        return urgent + self.words + self.rest + [item for item in self.servers if item['state'] == 'ready']

    @property
    def of_project(self):
        """The ones to show inside the project itself. Going back and sending have their own place in the history."""
        return [item for item in self.words + self.rest if item['project'] == self.project.pk and item['spot'] != 'history']

    @cached_property
    def spots(self):
        """How many things wait in each place. Projects that are not in use have no page to go to, so they only count in the others."""
        found, active = Counter(), set(active_projects().values_list('pk', flat=True))

        def light(spot, project, number=1):
            found['all'] += number
            button = {'review': 'work', 'failed': 'work', 'servers': 'settings', 'accounts': 'settings', 'copies': 'settings'}.get(spot)
            found.update({name: number for name in {button, f'{button}:{spot}' if button else spot} - {None, 'overview', 'history'}})
            if project in active:
                tab = 'history' if spot == 'history' else 'overview'
                found.update({name: number for name in ('projects', f'project:{project}', f'project:{project}:{tab}')})
        for spot, _, query, _ in self.pending:
            for project, number in query.order_by().values_list('project').annotate(number=Count('pk')):
                light(spot, project, number)
        for item in self.servers + self.rest:
            if not item['quiet']:
                light(item['spot'], item['project'])
        # A request that waits is also a thread to open, and its question is in the list of questions. The menu button counts each one once.
        held = waiting_relays(self.project)
        found['threads'] += held.count()
        found['menu'] = found['questions'] + found['threads']
        found['questions'] += held.filter(hold=Relay.Hold.QUESTION).count()
        found['questions:waiting'] = found['questions']
        return found

    @property
    def total(self):
        return self.spots['all']

    @cached_property
    def whole(self):
        """The same for every project, whichever the owner is working on."""
        return Needs() if self.project else self

    @property
    def elsewhere(self):
        """What waits in the projects that the owner is not looking at."""
        return self.whole.total - self.total

    def at(self, spot):
        """How many wait in one place. The pages of a project say theirs even when the owner is working on another one."""
        return self.elsewhere if spot == 'elsewhere' else (self.whole if spot.startswith('project:') else self).spots[spot]

    @property
    def more(self):
        """How many of them the dashboard leaves out."""
        return sum(max(0, found.count() - shown) for _, shown, found, _ in self.pending)

    @cached_property
    def things(self):
        return {(type(item['thing']).__name__, item['thing'].pk) for item in self.servers + self.rest if item['thing'] and not item['quiet']}

    def lit(self, thing):
        """Whether this is one of the things to solve."""
        if isinstance(thing, Job) and (thing.to_review or thing.pause):
            return True
        if isinstance(thing, Project):
            return bool(self.at(f'project:{thing.pk}'))
        return (type(thing).__name__, thing.pk) in self.things


def row(state, title, text, action, url, spot, project=None, who='', thing=None, quiet=False):
    return {'state': state, 'title': title, 'text': text, 'action': action, 'url': url, 'spot': spot, 'project': project, 'who': who, 'thing': thing, 'quiet': quiet}
