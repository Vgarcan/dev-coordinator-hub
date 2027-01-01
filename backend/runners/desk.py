"""The project manager and the departments, on top of the relays.

The owner writes to the manager. It answers, asks the owner, or passes the request to a department. The head
of the department answers, asks, or hires specialists for one task each. The models only choose: Office checks
every choice, keeps the limits and moves the work with ordinary code.

A request is a thread: the owner can reply at any time and it goes on from there. A reply wakes one agent, never all.
"""
from datetime import timedelta
import re

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import goals, notebook, pictures, works
from .cards import clean_choice
from .models import HIRES, QUESTIONS, Agent, Entry, Goal, Job, Relay
from .relays import proceed, snapshot, start
from .roles import ROLES, model_for

SPECIALISTS = {role.title: role for role in ROLES.values()}
NOBODY = '-'  # The owner leaves a note and wakes nobody.
PARTS = {Agent.Post.MANAGER: 'manager', Agent.Post.HEAD: 'lead'}


class Refused(Exception):
    """Why a message was not taken, in the owner's words."""


def manager_of(project):
    return project.agents.select_related('account__runner').filter(post=Agent.Post.MANAGER).first()


def heads(project):
    return project.agents.select_related('account__runner').filter(post=Agent.Post.HEAD)


def hired(role, head):
    """A specialist as the head of a department gets it: on its account, with the lightest model that can do that work."""
    return {'agent': role.title, 'account': head.account.name, 'model': model_for(role, head.account), 'effort': role.effort, 'instructions': role.instructions}


def people(project):
    """Who can answer in the threads of a project, by name: its manager, its departments, its other agents and who it could hire."""
    found = Agent.objects.select_related('account').filter(Q(project=project) | Q(project=None), account__runner=project.runner_id, account__ready=True)
    found = sorted(found, key=lambda agent: (list(Agent.Post.values).index(agent.post) if agent.post else 9, agent.project_id is None, agent.name))
    names = {}
    for agent in found:
        names.setdefault(agent.name, {**snapshot(agent), 'part': PARTS.get(agent.post, 'direct')})
    head = next((agent for agent in found if agent.post == Agent.Post.HEAD), None)
    for name, role in SPECIALISTS.items() if head else ():
        names.setdefault(name, {**hired(role, head), 'part': 'direct'})
    return names


def named(text, names):
    """The first person the owner calls with an @, such as @Development."""
    words = '|'.join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    found = re.search(rf'(?<![\w@])@({words})(?!\w)', text, re.IGNORECASE) if words else None
    return next(name for name in names if name.lower() == found[1].lower()) if found else ''


def named_step(project, text):
    names = people(project)
    return names.get(named(text, names))


def usual(relay, names):
    """Who answers when the owner names nobody: whoever made the change that waits for them, the manager, or the last one who spoke.

    Passing a correction through the manager costs as much as a third of the correction itself.
    """
    work = works.waiting(relay)
    manager = next((name for name, step in names.items() if step['part'] == 'manager'), '')
    return next((name for name in (work.job.agent if work and work.job else '', manager, relay.last.agent) if name in names), '')


def addressee(relay, text, to=''):
    """Who works on a message: the one the owner names, or the usual one."""
    names = people(relay.project)
    return names.get(named(text, names) or to) or names.get(usual(relay, names))


def open_request(project, prompt, user, goal=None, shown=(), to=None):
    """What the owner writes reaches the manager first, unless they chose who answers."""
    same = project.relays.filter(prompt=prompt, created__gt=timezone.now() - timedelta(seconds=20), jobs__state__in=Job.OPEN).first()
    if same:  # Two taps on the button are one request.
        return same
    with transaction.atomic():
        relay = Relay.objects.create(project=project, goal=goal, prompt=prompt, requested_by=user, managed=True, review=project.ask_first,
                                     max_tokens=project.budget, steps=[to or named_step(project, prompt) or {**snapshot(manager_of(project)), 'part': 'manager'}])
        pictures.save(relay, shown)
        start(relay, 1)
        if goal:
            Goal.objects.filter(pk=goal.pk, state=Goal.State.PLANNED).update(state=Goal.State.ACTIVE)
    return relay


def hires_left(relay):
    return max(0, HIRES - sum(step['part'] == 'worker' for step in relay.steps[relay.round:]))


def questions_left(relay):
    return max(0, QUESTIONS - relay.since.filter(kind=Entry.Kind.QUESTION).count())


def offer(job):
    """What this agent needs to know and may choose. Taking the job marks the owner's comments as read."""
    if job.kind == Job.Kind.CARD:
        return {}  # A summary is written from the code, not from what others remember.
    if works.allowed(job):
        job.works = True
        job.save(update_fields=['works'])
    relay, managed = job.relay, bool(job.relay_id and job.relay.managed)
    data = {'known': notebook.known(job.project, 5000 if job.kind == Job.Kind.MANAGE else notebook.FILE_CHARACTERS, job.prompt),
            'decided': notebook.decided(job.project, relay if managed else None), **works.offer(job)}
    if not managed:
        return data
    relay.entries.filter(kind=Entry.Kind.COMMENT, read=None).update(read=timezone.now())
    data |= {'comments': notebook.comments(relay), 'thread': notebook.conversation(relay), 'pictures': pictures.within_reach(relay), 'task': relay.steps[job.step - 1].get('task', ''), 'goal': goals.described(relay.goal)}
    if job.kind == Job.Kind.MANAGE:
        data |= {'recent': notebook.recent(job.project, relay), 'goals': goals.overview(job.project)}
    if job.kind in (Job.Kind.MANAGE, Job.Kind.LEAD):
        lead = job.kind == Job.Kind.LEAD
        data['office'] = {
            'department': job.agent if lead else '', 'informed': lead or informed(relay), 'questions': questions_left(relay), 'hires': hires_left(relay) if lead else 0,
            'departments': [] if lead else [{'name': head.name, 'purpose': head.purpose + _can(head)} for head in heads(job.project)],
            'people': [{'name': name, 'purpose': role.purpose} for name, role in SPECIALISTS.items()] if lead else []}
    return data


def _can(head):
    return ' It can change the code.' if head.level == Agent.Level.WORKS and works.possible(head.project) else ' It reads the code and cannot change it.'


def informed(relay):
    """Whether the manager has anything to answer from. On a project nobody has looked at yet it could only guess."""
    project = relay.project
    return bool(relay.round or project.card or project.file_notes.exists() or project.goals.exists() or notebook.decisions(project).exists()
                or notebook.recent(project, relay) or notebook.comments(relay))


def clean(job, data):
    """Accept only a choice that was on offer. Anything else is a badly formed answer."""
    asks = {'ask'} if questions_left(job.relay) else set()
    actions = {'answer'} | asks
    if job.kind == Job.Kind.MANAGE:
        names = set(heads(job.project).values_list('name', flat=True))
        kept = clean_choice(data, (actions if not names or informed(job.relay) else asks) | ({'assign'} if names else set()))
        if kept['action'] == 'assign' and kept['department'] not in names:
            raise ValueError('Unknown department')
        return kept
    left = hires_left(job.relay)
    kept = clean_choice(data, actions | ({'hire'} if left else set()))
    if kept['action'] == 'hire':
        if any(row['who'] not in SPECIALISTS for row in kept['hires']):
            raise ValueError('Unknown specialist')
        kept['hires'] = kept['hires'][:left]
    return kept


def advance(job):
    """An agent finished its part. Add what it chose to the plan and go on, or wait for the owner."""
    relay = Relay.objects.select_for_update().get(pk=job.relay_id)
    if job.state != Job.State.DONE or job.cancel_requested or relay.ended:
        return
    hold, same = '', dict(relay.steps[job.step - 1])
    if job.kind != Job.Kind.NOTE:
        result, unread = job.result, relay.entries.filter(kind=Entry.Kind.COMMENT, read=None)
        action = result.get('action', 'answer')
        if action == 'ask':
            Entry.objects.create(project_id=relay.project_id, relay=relay, kind=Entry.Kind.QUESTION, author=job.agent,
                                 text=result['question'], options=result['options'], suggestion=result['suggestion'])
            relay.steps.append(same)
            hold = Relay.Hold.QUESTION
        elif action == 'assign':
            relay.steps.append({**snapshot(heads(relay.project).get(name=result['department'])), 'part': 'lead'})
        elif action == 'hire':
            head = heads(relay.project).filter(name=job.agent).first() or heads(relay.project).first()
            for row in result['hires']:
                role = SPECIALISTS[row['who']]
                relay.steps.append({**(hired(role, head) if head else {'agent': role.title, 'model': '', 'effort': role.effort, 'instructions': role.instructions}),
                                    'account': job.account, 'part': 'worker', 'task': row['task']})
            relay.steps.append(same)
            hold = Relay.Hold.PLAN if relay.review else ''
        elif last := unread.first():  # The owner wrote while the answer was being written.
            names = people(relay.project)
            relay.steps.append(names.get(named(last.text, names)) or same)
        elif works.corrects(job, relay):
            relay.steps.append({**same, 'fix': True})
        relay.save(update_fields=['steps'])
    if job.step < len(relay.steps):
        proceed(relay, job.step + 1, hold)
    elif works.waiting(relay):
        Relay.objects.filter(pk=relay.pk).update(hold=Relay.Hold.CHANGE)


def tell(relay, text, user, shown=(), read=None):
    """Something the owner says in a thread."""
    entry = Entry.objects.create(project_id=relay.project_id, relay=relay, kind=Entry.Kind.COMMENT, author=user, text=text, read=read)
    pictures.save(relay, shown, entry)
    Relay.objects.filter(pk=relay.pk).update(moved=timezone.now())
    return entry


def answer(key, text, shown=()):
    """The owner answers a question. The answer also stays in the notebook."""
    with transaction.atomic():
        entry = Entry.objects.select_related('relay').get(pk=key)
        relay = Relay.objects.select_for_update().get(pk=entry.relay_id) if entry.relay_id else None
        if relay and relay.hold != Relay.Hold.QUESTION or not Entry.objects.filter(pk=key, answer='').update(answer=text, answered=timezone.now()):
            raise Refused('That question was already answered.')
        if relay:
            pictures.save(relay, shown, entry)
            proceed(relay, relay.next_step)


def reply(key, text, user, to='', shown=()):
    """The owner writes in a thread. Whoever is working reads it in the next step. When nobody is, it wakes one agent."""
    with transaction.atomic():
        relay = Relay.objects.select_for_update(of=('self',)).select_related('project__runner').get(pk=key)
        if to == NOBODY:
            return tell(relay, text, user, shown, read=timezone.now())
        if relay.last.is_open:
            return tell(relay, text, user, shown)
        if (work := works.waiting(relay)) and work.busy:
            raise Refused('The server is joining the change. Wait a few seconds and send it again.')
        if relay.state == 'waiting' and relay.hold != Relay.Hold.CHANGE:
            if relay.hold == Relay.Hold.QUESTION:
                return answer(relay.question.pk, text, shown)
            if not relay.managed:
                raise Refused('Decide first whether the next agent goes on.')
            tell(relay, text, user, shown)
            if relay.hold == Relay.Hold.PLAN:  # They want another plan: the department thinks again with what they said.
                relay.steps = [*relay.steps[:relay.last.step], relay.steps[-1]]
            else:
                relay.max_tokens = relay.used[0] + relay.project.budget
            relay.save(update_fields=['steps', 'max_tokens'])
            return start(relay, relay.next_step)
        wake(relay, tell(relay, text, user, shown), to)


def wake(relay, entry, to=''):
    """Go on with a thread where nobody was working: a new round, with its own maximum."""
    project, step = relay.project, addressee(relay, entry.text, to)
    if not project.usable or not step:
        raise Refused('That project or that agent is not available right now.')
    if not project.runner.talks:
        raise Refused('The program on this server is too old to go on with a thread. Update it first.')
    if not relay.managed:
        relay.steps = [{**plan, 'part': 'worker'} for plan in relay.steps[:-1]] + [{**relay.steps[-1], 'part': 'direct'}]
    relay.steps = [*relay.steps[:relay.last.step], {**step, 'entry': entry.pk}]
    relay.round, relay.managed, relay.ended, relay.hold, relay.max_tokens = relay.last.step, True, False, '', project.budget
    relay.save()
    Entry.objects.filter(pk=entry.pk).update(read=timezone.now())
    start(relay, len(relay.steps))
