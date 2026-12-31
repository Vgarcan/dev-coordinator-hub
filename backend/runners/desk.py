"""The project manager and the departments, on top of the relays.

The owner writes to the manager. It answers, asks the owner, or passes the request to a department. The head
of the department answers, asks, or hires specialists for one task each. The models only choose: Office checks
every choice, keeps the limits and moves the work with ordinary code.
"""
from django.db import transaction
from django.utils import timezone

from . import goals, notebook
from .cards import clean_choice
from .models import HIRES, QUESTIONS, Agent, Entry, Goal, Job, Relay
from .relays import proceed, snapshot, start
from .roles import ROLES, model_for

SPECIALISTS = {role.title: role for role in ROLES.values()}


def manager_of(project):
    return project.agents.select_related('account__runner').filter(post=Agent.Post.MANAGER).first()


def heads(project):
    return project.agents.select_related('account__runner').filter(post=Agent.Post.HEAD)


def open_request(project, prompt, user, goal=None):
    """What the owner writes always reaches the manager first."""
    with transaction.atomic():
        relay = Relay.objects.create(project=project, goal=goal, prompt=prompt, requested_by=user, managed=True, review=project.ask_first,
                                     max_tokens=project.budget, steps=[{**snapshot(manager_of(project)), 'part': 'manager'}])
        start(relay, 1)
        if goal:
            Goal.objects.filter(pk=goal.pk, state=Goal.State.PLANNED).update(state=Goal.State.ACTIVE)
    return relay


def hires_left(relay):
    return max(0, HIRES - sum(step['part'] == 'worker' for step in relay.steps))


def questions_left(relay):
    return max(0, QUESTIONS - relay.entries.filter(kind=Entry.Kind.QUESTION).count())


def offer(job):
    """What this agent needs to know and may choose. Taking the job marks the owner's comments as read."""
    if job.kind == Job.Kind.CARD:
        return {}  # A summary is written from the code, not from what others remember.
    relay, managed = job.relay, bool(job.relay_id and job.relay.managed)
    data = {'known': notebook.known(job.project, 5000 if job.kind == Job.Kind.MANAGE else notebook.FILE_CHARACTERS),
            'decided': notebook.decided(job.project, relay if managed else None)}
    if not managed:
        return data
    relay.entries.filter(kind=Entry.Kind.COMMENT, read=None).update(read=timezone.now())
    data |= {'comments': notebook.comments(relay), 'task': relay.steps[job.step - 1].get('task', ''), 'goal': goals.described(relay.goal)}
    if job.kind == Job.Kind.MANAGE:
        data |= {'recent': notebook.recent(job.project, relay), 'goals': goals.overview(job.project)}
    if job.kind in (Job.Kind.MANAGE, Job.Kind.LEAD):
        lead = job.kind == Job.Kind.LEAD
        data['office'] = {
            'department': job.agent if lead else '', 'informed': lead or informed(relay), 'questions': questions_left(relay), 'hires': hires_left(relay) if lead else 0,
            'departments': [] if lead else [{'name': head.name, 'purpose': head.purpose} for head in heads(job.project)],
            'people': [{'name': name, 'purpose': role.purpose} for name, role in SPECIALISTS.items()] if lead else []}
    return data


def informed(relay):
    """Whether the manager has anything to answer from. On a project nobody has looked at yet it could only guess."""
    project = relay.project
    return bool(project.card or project.file_notes.exists() or project.goals.exists() or notebook.decisions(project).exists()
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
        result = job.result
        if result['action'] == 'ask':
            Entry.objects.create(project_id=relay.project_id, relay=relay, kind=Entry.Kind.QUESTION, author=job.agent,
                                 text=result['question'], options=result['options'], suggestion=result['suggestion'])
            relay.steps.append(same)
            hold = Relay.Hold.QUESTION
        elif result['action'] == 'assign':
            relay.steps.append({**snapshot(heads(relay.project).get(name=result['department'])), 'part': 'lead'})
        elif result['action'] == 'hire':
            head = heads(relay.project).filter(name=job.agent).first() or heads(relay.project).first()
            for row in result['hires']:
                role = SPECIALISTS[row['who']]
                relay.steps.append({'agent': role.title, 'account': job.account, 'model': model_for(role, head.account) if head else '',
                                    'effort': role.effort, 'instructions': role.instructions, 'part': 'worker', 'task': row['task']})
            relay.steps.append(same)
            hold = Relay.Hold.PLAN if relay.review else ''
        elif relay.entries.filter(kind=Entry.Kind.COMMENT, read=None).exists():
            relay.steps.append(same)  # The owner wrote while the answer was being written.
        relay.save(update_fields=['steps'])
    if job.step < len(relay.steps):
        proceed(relay, job.step + 1, hold)


def go_on(relay):
    """Take the next step now, or as soon as the project finishes other work."""
    if relay.project.jobs.filter(state__in=Job.OPEN).exists():
        Relay.objects.filter(pk=relay.pk).update(hold=Relay.Hold.QUEUE)
    else:
        proceed(relay, relay.next_step)


def wake(runner):
    """Continue the requests that were waiting for their project to be free."""
    for key in Relay.objects.filter(project__runner=runner, hold=Relay.Hold.QUEUE, ended=False).order_by('created').values_list('pk', flat=True):
        with transaction.atomic():
            relay = Relay.objects.select_for_update().filter(pk=key, hold=Relay.Hold.QUEUE, ended=False).first()
            if relay:
                go_on(relay)


def answer(key, text):
    """The owner answers a question. The answer also stays in the notebook."""
    with transaction.atomic():
        entry = Entry.objects.select_related('relay').get(pk=key)
        relay = Relay.objects.select_for_update().get(pk=entry.relay_id) if entry.relay_id else None
        if relay and relay.hold != Relay.Hold.QUESTION or not Entry.objects.filter(pk=key, answer='').update(answer=text, answered=timezone.now()):
            return 'That question was already answered.'
        if relay:
            go_on(relay)
    return ''


def comment(relay, text, user):
    Entry.objects.create(project_id=relay.project_id, relay=relay, kind=Entry.Kind.COMMENT, author=user, text=text)


def revise(key, text, user):
    """The owner wants another plan: the department thinks again with what they said."""
    with transaction.atomic():
        relay = Relay.objects.select_for_update().get(pk=key)
        if relay.hold != Relay.Hold.PLAN:
            return 'That plan is no longer waiting for you.'
        comment(relay, text, user)
        relay.steps = [*relay.steps[:relay.last.step], relay.steps[-1]]
        relay.save(update_fields=['steps'])
        go_on(relay)
    return ''
