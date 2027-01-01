"""A request as the conversation it is: what the owner said, what each agent did and what is left to decide, in the order it happened."""
from django.db.models import Exists, OuterRef, Q, Subquery

from . import desk, undo, works
from .models import Entry, Job, Relay, Work
from .notebook import ANSWERED
from .office import unread

SHOWN = 30  # Messages of a long thread. The earlier ones are one tap away.


def told(relay):
    """Everything in a thread, oldest first. Each row says how to draw it."""
    pictures, taken = {}, {}
    for picture in relay.pictures.defer('data'):
        (taken if picture.job_id else pictures).setdefault(picture.job_id or picture.entry_id, []).append(picture)
    rows = [{'kind': 'owner', 'time': relay.created, 'text': relay.prompt, 'pictures': pictures.get(None, [])}]
    for entry in relay.entries.exclude(kind=Entry.Kind.DECISION):
        if entry.kind == Entry.Kind.COMMENT:
            rows.append({'kind': 'owner', 'time': entry.created, 'text': entry.text, 'pictures': pictures.get(entry.pk, []), 'waits': not entry.read})
            continue
        rows.append({'kind': 'question', 'time': entry.created, 'who': entry.author, 'entry': entry})
        if entry.answer:
            rows.append({'kind': 'owner', 'time': entry.answered, 'text': entry.answer, 'pictures': pictures.get(entry.pk, [])})
    for job in relay.jobs.select_related('project__runner').defer('instructions', 'prompt'):
        job.relay = relay
        rows += [{**row, 'job': job, 'who': job.agent, 'time': job.finished or job.created, 'pictures': () if number else taken.get(job.pk, ())}
                 for number, row in enumerate(_done(job, relay))]
    rows += [{'kind': 'decided', 'time': work.moved, 'work': work} for work in relay.works.exclude(state__in=Work.OPEN)]
    return sorted(rows, key=lambda row: row['time'])


def change(relay):
    """The change that waits in a thread, ready to read."""
    work = works.waiting(relay)
    if work:
        work.shown = [{**row, 'lines': undo.lines(row['patch']), 'delicate': works.delicate(row['path'])} for row in work.files]
        work.careful = [row['path'] for row in work.shown if row['delicate']]
        work.hidden = work.more or any(row.get('cut') for row in work.shown)  # Something the owner cannot read here.
    return work


def _done(job, relay):
    """What one agent left in the thread."""
    if job.is_open:
        return [{'kind': 'working', 'last': job.events.last()}]
    if job.state != Job.State.DONE:
        return [{'kind': 'stopped'}]
    if job.kind == Job.Kind.NOTE:
        return [{'kind': 'note'}]
    action, text = job.result.get('action', 'answer'), job.result.get('answer', '')
    said = [{'kind': 'answer', 'text': text}] if text else []
    if action == 'assign':
        return said + [{'kind': 'line', 'text': f'passed it to {job.result["department"]}'}]
    if job.step < len(relay.steps) and relay.steps[job.step].get('fix'):
        return said + [{'kind': 'line', 'text': 'is correcting it, because the tests fail'}]
    if action == 'hire' and not (relay.plan and relay.last.pk == job.pk):  # Otherwise it waits for permission, with its own buttons.
        return said + [{'kind': 'line', 'text': 'hired ' + ' and '.join(row['who'] for row in job.result['hires'])}]
    return said  # A question is a row of its own.


def context(request, relay):
    """What the pages that show a thread need."""
    rows = told(relay)
    asked = request.GET.get('more', '')
    shown = SHOWN * (int(asked) if asked.isascii() and asked.isdigit() and 0 < len(asked) < 4 else 1)
    job, names = relay.last, desk.people(relay.project) if relay.project.usable else {}
    usual = desk.usual(relay, names)
    used, silent = relay.used
    return {
        'work': change(relay),
        'relay': relay, 'project': relay.project, 'job': job, 'rows': rows[-shown:], 'earlier': max(0, len(rows) - shown), 'more': shown // SHOWN + 1,
        'answered': relay.state == 'done' and job.result.get('answer') and job, 'used': used, 'silent': silent, 'left': relay.steps[job.step:],
        'people': [name for name in names if name != usual], 'usual': usual,
        # A question and a plan have their own box to write in.
        'can_reply': bool(names) and relay.project.runner.talks and not (relay.state == 'waiting' and (relay.hold in (Relay.Hold.QUESTION, Relay.Hold.PLAN) or not relay.managed)),
    }


def inbox(project=None):
    """The threads, the ones that moved last first, with who was the last to work on each and whether it has something new."""
    last = Job.objects.filter(relay=OuterRef('pk')).order_by('-created')
    found = Relay.objects.select_related('project').annotate(
        agent=Subquery(last.values('agent')[:1]), new=Exists(unread().filter(relay=OuterRef('pk')))).order_by('-moved', '-pk')
    return found.filter(project=project) if project else found


def search(found, words):
    """Threads where these words were said by anybody."""
    jobs = Job.objects.filter(ANSWERED, relay=OuterRef('pk'), result__answer__icontains=words)
    return found.filter(Q(prompt__icontains=words) | Q(project__key__icontains=words) | Exists(Job.objects.filter(relay=OuterRef('pk'), agent__icontains=words))
                        | Exists(Entry.objects.filter(Q(text__icontains=words) | Q(answer__icontains=words), relay=OuterRef('pk'))) | Exists(jobs))
