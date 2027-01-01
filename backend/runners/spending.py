"""Where the work of the agents went, worked out from what each step reported. No model takes part in this.

Amounts are Office dollars, explained in prices.py.
"""
from datetime import datetime, time, timedelta
from math import sqrt
from statistics import median

from django.db.models import Sum
from django.utils import timezone
from django.utils.formats import date_format

from . import prices
from .models import WINDOWS, Account, Job

PERIODS = {'7': '7 days', '30': '30 days', '90': '3 months'}
PLAN_DAYS = 60
WEEKS = 12  # How far back the value of a plan is followed.
ENOUGH = 10  # Points of a counter. Providers round them, so with fewer the result says little.


def week(jobs):
    """What was spent in the last seven days."""
    return jobs.order_by().filter(finished__gte=timezone.now() - timedelta(days=7)).aggregate(total=Sum('cost', default=0))['total']


def ran(jobs, since):
    return jobs.filter(started__isnull=False, finished__gte=since).order_by('finished')


def spread(rows, key, name=None):
    """Add up by one thing, most expensive first. The bar of the first one fills the line. What has no known price is left out."""
    found = {}
    for job in rows:
        if not job.cost:
            continue
        row = found.setdefault(key(job), {'name': (name or key)(job), 'cost': 0, 'steps': 0, 'job': job, 'family': prices.family(job.ran_on)})
        row['cost'] += job.cost
        row['steps'] += 1
    found = sorted(found.values(), key=lambda row: -row['cost'])
    for row in found:
        row['percent'] = round(100 * row['cost'] / found[0]['cost'], 1)
    return found


def round_up(value):
    """The first clean number that covers it, for the top of a chart."""
    size = 10 ** (len(str(int(value))) - 1)
    return next(int(size * step) for step in (1, 2, 4, 6, 8, 10) if size * step >= value) if value > 1 else 2


def chart(rows, first, today, weekly, height=150):
    """One column for each day or week, with the models one on top of another. Everything is measured here, in pixels."""
    step = 7 if weekly else 1
    days = [first + timedelta(days=number) for number in range(0, (today - first).days + 1, step)]
    columns = [{'when': ('Week of ' if weekly else '') + date_format(day, 'D j M' if not weekly else 'j M'),
                'label': date_format(day, 'D' if len(days) == 7 else 'j M'), 'total': 0, 'costs': {}} for day in days]
    names = {}
    for job in rows:
        if not job.cost:
            continue
        column, family = columns[(timezone.localdate(job.finished) - first).days // step], prices.family(job.ran_on)
        column['total'] += job.cost
        column['costs'][family] = column['costs'].get(family, 0) + job.cost
        names.setdefault(family, set()).add(prices.label(job.ran_on))
    top, every = round_up(max(column['total'] for column in columns)), max(1, round(len(days) / 3))
    names = {family: ' and '.join(sorted(found)) for family, found in names.items()}
    for number, column in enumerate(columns):
        # Labels count back from today, so the last one is always there. Three fit on the narrowest phone.
        column['show'] = len(days) == 7 or (len(days) - 1 - number) % every == 0
        column['parts'] = [{'name': names[family], 'family': family, 'cost': cost} for family, cost in sorted(column['costs'].items())]
        column['bars'], floor = [], height
        for part in column['parts']:
            tall = max(2, round(height * part['cost'] / top))
            gap = 2 if column['bars'] and tall > 4 else 0  # The background separates one model from the next.
            floor -= tall
            column['bars'].append({'family': part['family'], 'y': max(0, floor), 'height': tall - gap})
        if column['bars']:
            last = column['bars'][-1]
            last['square'] = {'y': last['y'] + 4, 'height': last['height'] - 4} if last['height'] > 8 else None
    return {'columns': columns, 'ticks': [top, top // 2, 0], 'height': height,
            'legend': [{'family': family, 'name': names[family]} for family in sorted(names)]}


def group(rows):
    """Steps that answered the same request, as one. The most expensive step says which model it was mostly done with."""
    found = {}
    for job in rows:
        found.setdefault(job.relay_id or job.pk, []).append(job)
    return [{'last': jobs[-1], 'cost': sum(job.cost or 0 for job in jobs), 'model': (most := max(jobs, key=lambda job: job.cost or 0)).ran_on,
             'account': (most.project.runner_id, most.account), 'seconds': sum((job.finished - job.started).total_seconds() for job in jobs), 'useful': jobs[-1].accepted} for jobs in found.values()]


def worth(requests):
    """What a useful answer cost, counting the ones that were not. Only what the owner marked says anything."""
    marked = [item for item in requests if item['useful'] is not None]
    useful = sum(item['useful'] for item in marked)
    return {'marked': len(marked), 'useful': useful, 'each': round(sum(item['cost'] for item in marked) / useful) if useful else None}


def accounts(rows, requests, known, idle):
    """What each account took and what its answers cost. With `idle`, accounts without work are there too, so that none is forgotten."""
    def whose(job):
        return job.project.runner_id, job.account
    names = {(item.runner_id, item.name): item for item in known}
    several = len({runner for runner, _ in names} | {job.project.runner_id for job in rows}) > 1
    found = {whose(job): [] for job in rows} | {key: [] for key in names if idle and key not in {whose(job) for job in rows}}
    for job in rows:
        found[whose(job)].append(job)
    total, shown = sum(job.cost or 0 for job in rows), []
    for key, jobs in found.items():
        own, cost = [item for item in requests if item['account'] == key], sum(job.cost or 0 for job in jobs)
        shown.append({
            **worth(own), 'name': key[1], 'account': names.get(key), 'cost': cost, 'steps': len(jobs), 'share': round(100 * cost / total) if total else 0,
            'provider': names[key].maker if key in names else prices.provider(jobs[0].ran_on),
            'server': (names[key].runner.name if key in names else jobs[0].project.runner.name) if several else '',
            'average': round(sum(item['cost'] for item in own) / len(own)) if own else None,
            'models': spread(jobs, lambda job: prices.label(job.ran_on))})
    return sorted(shown, key=lambda row: (-row['cost'], row['name'].lower()))


def models(requests):
    """Models side by side, from what they were given. The work differs, so this shows and does not judge."""
    found = {}
    for item in requests:
        found.setdefault(prices.label(item['model']), []).append(item)
    rows = [{'name': name, 'family': prices.family(items[0]['model']), 'requests': len(items), 'cost': round(sum(item['cost'] for item in items) / len(items)),
             'time': took(median(item['seconds'] for item in items)), **worth(items)} for name, items in found.items()]
    return sorted(rows, key=lambda row: -row['requests'])


def took(seconds):
    return f'{round(seconds)} s' if seconds < 100 else f'{round(seconds / 60)} min'


def measure(moves):
    """What one point of a counter buys: how far it moved against what the work cost at public prices.

    Providers publish prices and not how much each model takes from a plan, so this is our own figure. Each reading is
    rounded, but adding many up the rounding evens out: the error falls with the square root of the points seen.
    """
    points, cost = sum(move['points'] for move in moves), sum(move['cost'] for move in moves)
    row = {'points': points, 'cost': cost, 'steps': len(moves), 'known': points >= ENOUGH, 'enough': ENOUGH}
    if row['known']:
        row |= {'point': round(cost / points), 'whole': round(100 * cost / points), 'margin': round(100 / sqrt(points))}
    return row


def change(moves, today):
    """The last four weeks against the four before. Only a difference larger than both margins says anything."""
    now, before = (measure([move for move in moves if start <= (today - move['day']).days < start + 28]) for start in (0, 28))
    if not (now['known'] and before['known']):
        return None
    percent = round(100 * now['point'] / before['point']) - 100
    return {'percent': abs(percent), 'more': percent > 0, 'clear': abs(percent) > sqrt(now['margin'] ** 2 + before['margin'] ** 2)}


def trend(moves, today, height=150):
    """What one point bought each week, to see whether the plan gives more or less for the same price."""
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(weeks=number) for number in reversed(range(WEEKS))]
    weeks = [measure([move for move in moves if start <= move['day'] < start + timedelta(weeks=1)]) for start in starts]
    if sum(week['known'] for week in weeks) < 2:
        return None
    top = round_up(max(week.get('point', 0) for week in weeks))
    return {'ticks': [top, top // 2, 0], 'height': height, 'columns': [
        {'label': date_format(start, 'j M'), 'show': (WEEKS - 1 - number) % 4 == 0, 'when': date_format(start, 'j M'), **week,
         'tall': max(2, round(height * week['point'] / top)) if week['known'] else 0,
         'y': height - max(2, round(height * week['point'] / top)) if week['known'] else height} for number, (start, week) in enumerate(zip(starts, weeks))]}


def subscriptions(period):
    """What was taken out of each subscription, what it could give and whether that is changing."""
    today, days = timezone.localdate(), int(period)
    moves, taken = {}, {}
    ran_plans = Job.objects.filter(plan__isnull=False, cost__gt=0, finished__gte=timezone.now() - timedelta(weeks=WEEKS))
    for runner, name, model, plan, cost, finished in ran_plans.order_by().values_list('project__runner', 'account', 'used_model', 'plan', 'cost', 'finished'):
        for kind, (before, after) in plan.items():
            moves.setdefault((runner, name, kind), []).append(
                {'points': after - before, 'cost': cost, 'model': prices.label(model), 'day': timezone.localdate(finished)})
    ended = Job.objects.filter(started__isnull=False, finished__gte=timezone.now() - timedelta(days=days)).order_by()
    for row in ended.values('project__runner', 'account').annotate(
            read=Sum('tokens_in', default=0), reused=Sum('tokens_cached', default=0), written=Sum('tokens_out', default=0), cost=Sum('cost', default=0)):
        taken[row['project__runner'], row['account']] = {**row, 'tokens': row['read'] + row['reused'] + row['written']}
    found = []
    for account in Account.objects.select_related('runner').order_by('provider', 'name'):
        key, windows = (account.runner_id, account.name), []
        for kind, label in WINDOWS.items():
            seen = moves.get((*key, kind), [])
            recent = [move for move in seen if (today - move['day']).days < PLAN_DAYS]
            by_model = {model: measure([move for move in recent if move['model'] == model]) for model in {move['model'] for move in recent}}
            windows.append({'kind': kind, 'label': label, **measure(recent), 'change': change(seen, today), 'trend': trend(seen, today),
                            'models': sorted(({'name': model, **row} for model, row in by_model.items() if row['known']), key=lambda row: -row['point']) if len(by_model) > 1 else []})
        out = taken.get(key, {'read': 0, 'reused': 0, 'written': 0, 'cost': 0, 'tokens': 0})
        week = windows[-1]
        month = round(week['whole'] * 30 / 7) if week['known'] else None  # All of the plan, week after week.
        found.append({**out, 'account': account, 'windows': windows, 'month': month,
                      'each': month / 1_000_000 / account.price if month and account.price else None,
                      'used': round(100 * out['cost'] / (month * days / 30)) if month else None})
    return found


def report(jobs, period, known=(), idle=True):
    """Everything the page shows for one period."""
    today, weekly = timezone.localdate(), period == '90'
    first = today - timedelta(days=int(period) - 1)
    first -= timedelta(days=first.weekday() if weekly else 0)
    rows = list(ran(jobs, timezone.make_aware(datetime.combine(first, time.min))).select_related('project__runner').defer('result', 'instructions'))
    requests, kinds = group(rows), [0, 0, 0]
    priced = [item for item in requests if item['cost']]  # The rest would only make the averages look low.
    for job in rows:
        shares = prices.parts(job.ran_on, job.tokens_in, job.tokens_cached, job.tokens_out)
        if job.cost and shares and sum(shares):
            for place, share in enumerate(shares):
                kinds[place] += job.cost * share / sum(shares)
    total = sum(job.cost or 0 for job in rows)
    return {
        'total': total, 'steps': len(rows), 'requests': len(requests), 'average': round(total / len(priced)) if priced else None,
        'worth': worth(priced), 'chart': chart(rows, first, today, weekly) if total else None,
        'by_account': accounts(rows, priced, known, idle),
        'by_project': spread(rows, lambda job: job.project_id, lambda job: job.project.title),
        'by_agent': spread(rows, lambda job: (job.project_id, job.agent), lambda job: job.agent or 'No agent'),
        'by_model': spread(rows, lambda job: prices.label(job.ran_on)),
        'kinds': [{'name': name, 'text': text, 'cost': round(cost), 'percent': round(100 * cost / (sum(kinds) or 1))} for name, text, cost in zip(
            ('Reading', 'Reusing', 'Writing'), ('what they saw for the first time', 'what they had just read', 'their notes and answers'), kinds)],
        'lost': sum(job.cost or 0 for job in rows if job.state != Job.State.DONE), 'unknown': sum(job.cost is None for job in rows),
        'costliest': sorted(priced, key=lambda item: -item['cost'])[:5], 'models': models(priced),
    }
