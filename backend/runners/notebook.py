"""What a project remembers, so that nobody pays twice to learn it.

Three things: what each file holds, tied to the version git gives it; what the owner decided; and how
the latest requests ended. Office keeps and hands them over with ordinary code.
"""
import re

from django.db.models import Q
from django.utils import timezone
from django.utils.formats import date_format

from .models import Entry, FileNote, Job, Work

FILES = 300
FILE_CHARACTERS = 8_000
ABOUT = 240
MESSAGES = 12  # Of a thread, for who goes on with it.
OWNER = 'The person responsible'
DECIDED = {Work.State.JOINED: 'accepted the change “{}”. It is in the project now.', Work.State.DROPPED: 'discarded the change “{}”. The project does not have it.',
           Work.State.FAILED: 'accepted the change “{}”, but the project had changed on the same lines. The project does not have it.'}
ANSWERED = Q(state=Job.State.DONE) & (Q(kind=Job.Kind.ASK) | Q(result__action='answer'))


def fit(lines, limit):
    """As many whole lines as fit, in the order given."""
    kept, size = [], 0
    for line in lines:
        if size + len(line) + 1 > limit:
            break
        kept.append(line)
        size += len(line) + 1
    return kept


def learn(project, result, stale):
    """Keep what an agent learned and forget what no longer matches. Whatever is badly formed is left out."""
    paths = [path for path in stale if isinstance(path, str)][:FILES] if isinstance(stale, list) else []
    if paths:
        project.file_notes.filter(path__in=paths).delete()
    rows = result.get('learned') if isinstance(result, dict) else None
    for row in rows[:60] if isinstance(rows, list) else ():
        values = [row.get(name) for name in ('path', 'blob', 'about')] if isinstance(row, dict) else [None]
        if all(isinstance(value, str) and value.strip() and '\x00' not in value for value in values) and len(values[0]) <= 400 and len(values[1]) <= 64:
            about = values[2].encode('utf-8', 'ignore').decode()[:ABOUT]
            FileNote.objects.update_or_create(project=project, path=values[0], defaults={'blob': values[1], 'about': about})


def known(project, limit=FILE_CHARACTERS, request=''):
    """Notes about files: first the ones that share words with the request, then the newest. The server drops the ones that changed."""
    words = set(re.findall(r'\w{4,}', request.lower()))
    rows, size = [], 0
    for note in sorted(project.file_notes.all()[:FILES], key=lambda note: -sum(word in f'{note.path} {note.about}'.lower() for word in words)):
        size += len(note.path) + len(note.about)
        if size > limit:
            break
        rows.append({'path': note.path, 'blob': note.blob, 'about': note.about})
    return rows


def decisions(project):
    """What the owner answered or wrote down. A department cannot decide for them: old entries of that kind belong to a request."""
    return project.entries.filter(Q(kind=Entry.Kind.DECISION, relay=None) | Q(kind=Entry.Kind.QUESTION) & ~Q(answer=''))


def decided(project, but=None):
    lines = [f'- {item.text} -> {item.answer}' if item.answer else f'- {item.text}' for item in (decisions(project).exclude(relay=but) if but else decisions(project))[:60]]
    return '\n'.join(fit([' '.join(line.split())[:700] for line in lines], 4000))


def comments(relay):
    """What was asked, answered and said after the message they are working on, oldest first."""
    lines = []
    for item in relay.since.order_by('created', 'pk'):
        if item.kind == Entry.Kind.COMMENT:
            lines.append(f'- {item.text}')
        elif item.answer:
            lines.append(f'- You asked: {item.text} The answer: {item.answer}')
    # The newest matter most, so the oldest are the ones left out.
    return '\n'.join(reversed(fit([line[:3000] for line in reversed(lines)], 8000)))


def conversation(relay):
    """What was said before the message they are working on: how it started and the last messages, never the whole thread."""
    opening = relay.opening
    if not opening:
        return ''
    said = [(item.created, OWNER, item.text) for item in relay.entries.filter(kind=Entry.Kind.COMMENT, pk__lt=opening.pk)[:MESSAGES]]
    said += [(item.answered, OWNER, f'(asked: {item.text}) {item.answer}') for item in relay.entries.filter(kind=Entry.Kind.QUESTION, pk__lt=opening.pk).exclude(answer='')[:MESSAGES]]
    said += [(job.finished, job.agent, job.result['answer']) for job in relay.jobs.filter(ANSWERED, step__lte=relay.round)[:MESSAGES]]
    said += [(work.moved, OWNER, f'({DECIDED[work.state].format(work.title)})') for work in relay.works.filter(state__in=DECIDED, moved__lt=opening.created)]
    said = [(who, text) for _, who, text in sorted(said, key=lambda row: row[0], reverse=True)][:MESSAGES]
    lines = [f'{who}: {cut(text, 2500 if number < 2 else 500)}' for number, (who, text) in enumerate(said)]
    kept = fit(lines, 6000)
    left = ['(Older messages are left out.)'] if len(kept) < len(lines) or len(said) == MESSAGES else []
    return '\n\n'.join([f'{OWNER}: {cut(relay.prompt, 1500)}', *left, *reversed(kept)])


def cut(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def recent(project, but):
    """How the latest requests ended, so that the manager can answer without waking anybody."""
    found = project.jobs.select_related('relay').filter(ANSWERED).exclude(relay=but)
    lines = []
    for job in found.order_by('-created')[:6]:
        day = date_format(timezone.localtime(job.finished or job.created), 'j M')
        work = job.relay.works.first() if job.relay_id else None
        state = f' (its change: {work.get_state_display().lower()})' if work else ''
        lines.append(f'- {day}, {job.agent}: {job.title[:200]}{state}\n  {" ".join(job.result["answer"].split())[:700]}')
    return '\n'.join(fit(lines, 5000))
