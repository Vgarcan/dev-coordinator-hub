"""Several agents share one request and work in turns.

Office passes the work on with ordinary code: each agent leaves a short note and the next one
starts from it. The owner approves the agents, their order and the most tokens before it starts.
"""
from django.db import transaction
from django.db.models import Avg, F
from django.utils import timezone

from .models import Account, Job, Relay

MAX_STEPS = 4
BUDGETS = (50_000, 100_000, 200_000, 400_000)
NOTE = 3800  # Characters of each note that the next agents receive.
NOTES = 11_500  # And of all of them together.
SNAPSHOT = ('agent', 'account', 'model', 'effort', 'instructions')
PARTS = {'manager': Job.Kind.MANAGE, 'lead': Job.Kind.LEAD, 'worker': Job.Kind.NOTE, 'direct': Job.Kind.ASK}


def snapshot(agent):
    """What the owner approved. Later changes to the agent do not alter a relay in progress."""
    return {'agent': agent.name, 'account': agent.account.name, 'model': agent.effective_model,
            'effort': agent.effort, 'instructions': agent.instructions}


def usual(project):
    """What a request on this project has used on average, to choose a sensible maximum."""
    return project.jobs.filter(tokens_in__isnull=False).order_by().aggregate(
        value=Avg(F('tokens_in') + F('tokens_out')))['value']


def create(project, agents, prompt, user, max_tokens, review=False):
    with transaction.atomic():
        relay = Relay.objects.create(project=project, prompt=prompt, requested_by=user, max_tokens=max_tokens,
                                     review=review, steps=[snapshot(agent) for agent in agents])
        start(relay, 1)
    return relay


def start(relay, step):
    """Queue one agent. Only the last one writes an answer; the others leave a note."""
    Relay.objects.filter(pk=relay.pk).update(hold='', moved=timezone.now())
    plan, asked = relay.steps[step - 1], relay.opening
    kind = PARTS[plan['part']] if relay.managed else Job.Kind.ASK if step == len(relay.steps) else Job.Kind.NOTE
    return Job.objects.create(
        project_id=relay.project_id, relay=relay, step=step, prompt=asked.text if asked else relay.prompt, requested_by=relay.requested_by,
        kind=kind, **{name: plan[name] for name in SNAPSHOT})


def advance(job):
    """A step just finished. Start the next one, or leave the relay waiting for its owner."""
    relay = Relay.objects.select_for_update().get(pk=job.relay_id)
    if job.state != Job.State.DONE or job.cancel_requested or job.step >= len(relay.steps) or relay.ended:
        return
    proceed(relay, job.step + 1, Relay.Hold.REVIEW if relay.review else '')


def proceed(relay, step, hold=''):
    """Start a step unless the owner has to decide first. What an agent needs to ask comes before the maximum."""
    if hold not in (Relay.Hold.QUESTION, Relay.Hold.PLAN):
        used, silent = relay.used
        hold = Relay.Hold.BUDGET if used >= relay.max_tokens else Relay.Hold.UNKNOWN if silent else hold
    if hold:
        Relay.objects.filter(pk=relay.pk).update(hold=hold)
    else:
        start(relay, step)


def resume(key):
    """The owner says go on: the next step, or the same one again if it did not finish. Returns a problem in words."""
    with transaction.atomic():
        relay = Relay.objects.select_for_update(of=('self',)).select_related('project__runner').get(pk=key)
        if relay.state not in ('waiting', 'stopped') or relay.ended:
            return 'There is nothing to continue.'
        if relay.hold == Relay.Hold.QUESTION:
            return 'Answer the question first.'
        if relay.hold == Relay.Hold.CHANGE:
            return 'Accept the change or discard it first.'
        plan = relay.steps[relay.next_step - 1]
        if not relay.project.usable or not Account.objects.filter(
                runner=relay.project.runner_id, name=plan['account'], ready=True).exists():
            return f'The project or the {plan["account"]} account is not available right now.'
        if relay.hold == Relay.Hold.BUDGET or relay.last.error == Job.Error.BUDGET:  # Saying go on allows the same again. Otherwise it would stop after every step.
            relay.max_tokens = relay.used[0] + relay.project.budget
            relay.save(update_fields=['max_tokens'])
        start(relay, relay.next_step)
    return ''


def notes_for(job):
    """The notes of the agents before this one since the owner last wrote, each cut to a safe length."""
    if not job.relay_id:
        return ''
    done = {item.step: item for item in job.relay.jobs.filter(state=Job.State.DONE, step__gt=job.relay.round, step__lt=job.step).order_by('created')}
    parts = []
    for step, item in sorted(done.items()):
        note = item.result
        if 'answer' in note:
            if item.kind != Job.Kind.MANAGE and note['answer']:
                parts.append(f'{step}. {item.agent}, before this\n{note["answer"]}'[:NOTE])
            continue
        text = [f'{step}. {item.agent}', note['summary']]
        text += ['Files: ' + ', '.join(note['files'])] if note['files'] else []
        text += ['Missing or doubtful: ' + '; '.join(note['open'])] if note['open'] else []
        parts.append('\n'.join(text)[:NOTE])
    kept, size = [], 0
    for part in reversed(parts):  # The newest matter most.
        size += len(part) + 2
        if size > NOTES:
            break
        kept.insert(0, part)
    return '\n\n'.join(kept)


def turn(job):
    if not job.relay_id or job.relay.managed:
        return {}
    names = [''] + [plan['agent'] for plan in job.relay.steps] + ['']
    return {'step': job.step, 'steps': len(job.relay.steps), 'before': names[job.step - 1], 'after': names[job.step + 1]}
