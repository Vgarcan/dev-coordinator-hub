"""Turn the picture a server sent of its branches into a timeline: one row per change, with its line drawn beside it."""
from datetime import datetime, timezone as zones
from itertools import groupby

from django.utils import timezone
from django.utils.formats import date_format

LANES = 6  # The most lines side by side. A phone has no room for more.
STEP, EDGE = 14, 9


def _x(lane):
    return EDGE + min(lane, LANES - 1) * STEP


def draw(commits, base):
    """Give each change its lane and the lines that cross its row. The main branch keeps the first lane."""
    known = {row['id'] for row in commits}
    lanes, seen = [base if base in known else None], set()  # What each lane waits for, and which ones already have a line.
    drawn = []
    for row in commits:
        here = lanes.index(row['id']) if row['id'] in lanes else next((i for i, item in enumerate(lanes) if item is None and i), len(lanes))
        lines = []
        for lane, item in enumerate(lanes):
            if item is None or lane not in seen:
                continue
            if item == row['id']:
                lines.append((lane, lane, 0, here, 50))
            else:
                lines.append((lane, lane, 0, lane, 100))
        for lane, item in enumerate(lanes):
            if item == row['id']:
                lanes[lane] = None
                seen.discard(lane)
        if here == len(lanes):
            lanes.append(None)
        for number, parent in enumerate(row['parents']):
            if parent in lanes and (number or lanes.index(parent) < here):
                lane = lanes.index(parent)  # Joins a line further to the left, so the main one never bends.
            else:
                free = [here] if number == 0 and lanes[here] is None else [i for i, item in enumerate(lanes) if item is None and i]
                lane = free[0] if free else len(lanes)
                lanes[lane:lane + 1] = [parent]
            seen.add(lane)
            lines.append((lane if number else here, here, 50, lane, 100))  # A joined branch keeps its own colour.
        drawn.append({**row, 'lane': min(here, LANES - 1), 'x': _x(here), 'lines': [
            {'lane': min(colour, LANES - 1),
             'd': f'M{_x(a)} {top}L{_x(b)} {bottom}' if a == b else f'M{_x(a)} {top}C{_x(a)} {(top + bottom) // 2} {_x(b)} {(top + bottom) // 2} {_x(b)} {bottom}'}
            for colour, a, top, b, bottom in lines]})
    return drawn, _x(min(max((row['lane'] for row in drawn), default=0) + 1, LANES - 1)) + EDGE


def branches(data):
    """Three groups: work that is still open, work that another branch carries, and work the main branch already has."""
    groups = {'open': [], 'inside': [], 'done': []}
    for row in data['branches']:
        if row['name'] != data['base']:
            row = {**row, 'current': row['name'] == data['branch'] and row['here']}
            groups['done' if not row['ahead'] else 'inside' if row['inside'] else 'open'].append(row)
    return groups


def timeline(data):
    """Days with their changes, newest first."""
    rows, width = draw(data['commits'], data['base_commit'])
    names = {}
    for row in data['branches']:
        names.setdefault(row['commit'], []).append({'name': row['name'], 'current': row['name'] == data['branch'], 'base': row['name'] == data['base']})
    now = timezone.localdate()

    def day(row):
        return timezone.localtime(datetime.fromtimestamp(row['time'], zones.utc)).date()
    days = []
    for date, items in groupby(rows, day):
        gone = (now - date).days
        days.append({'title': 'Today' if gone == 0 else 'Yesterday' if gone == 1 else date_format(date, 'j M' if date.year == now.year else 'j M Y'), 'rows': [
            {**row, 'names': names.get(row['id'], []), 'at': timezone.localtime(datetime.fromtimestamp(row['time'], zones.utc)),
             'merge': len(row['parents']) > 1} for row in items]})
    return {'days': days, 'width': width}
