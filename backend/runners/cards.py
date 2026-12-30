"""Bound what an agent returns. It was written by a model, so nothing in it is trusted."""

TEXT = 1200
ANSWER = 20_000
ITEMS = 25
LISTS = ('stack', 'risks', 'questions', 'next_steps')
TABLES = {'commands': ('name', 'command', 'source'), 'layout': ('path', 'purpose')}


def _text(value, limit=TEXT):
    if not isinstance(value, str):
        raise ValueError('Expected text')
    # PostgreSQL rejects NUL and unpaired surrogates, which JSON can carry.
    value = value.replace('\x00', '').encode('utf-8', 'ignore').decode().strip()
    if not value:
        raise ValueError('Expected text')
    return value[:limit]


def _items(value):
    if not isinstance(value, list):
        raise ValueError('Expected a list')
    return value[:ITEMS]


def brief(card, limit=4000):
    """An accepted summary in a few lines, so an agent does not start by reading the whole project."""
    if not card:
        return ''
    lines = [card['summary'], 'Built with: ' + ', '.join(card['stack']) if card['stack'] else '',
             *(f'{row["path"]}: {row["purpose"]}' for row in card['layout']),
             *(f'{row["name"]}: {row["command"]}' for row in card['commands'])]
    kept = ''
    for line in filter(None, lines):
        if len(kept) + len(line) >= limit:
            break
        kept += line + '\n'
    return kept


def clean_answer(data):
    if not isinstance(data, dict):
        raise ValueError('Expected an object')
    return {'answer': _text(data.get('answer'), ANSWER)}


def clean_note(data):
    """A note for the next agent. Short on purpose, and an empty line in a list is not worth losing it."""
    if not isinstance(data, dict):
        raise ValueError('Expected an object')

    def lines(name, items, limit):
        value = data.get(name)
        if not isinstance(value, list):
            raise ValueError('Expected a list')
        return [_text(item, limit) for item in value if not isinstance(item, str) or item.replace('\x00', '').strip()][:items]
    return {'summary': _text(data.get('summary'), 1400), 'files': lines('files', 12, 120), 'open': lines('open', 6, 200)}


def clean_card(data):
    """Keep only known fields with plain text. Raise ValueError otherwise."""
    if not isinstance(data, dict):
        raise ValueError('Expected an object')
    card = {'summary': _text(data.get('summary'))}
    for name in LISTS:
        card[name] = [_text(item) for item in _items(data.get(name))]
    for name, columns in TABLES.items():
        rows = []
        for item in _items(data.get(name)):
            if not isinstance(item, dict):
                raise ValueError('Expected an object')
            rows.append({column: _text(item.get(column)) for column in columns})
        card[name] = rows
    return card
