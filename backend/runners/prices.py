"""What the work of each model costs, so that models and providers can be compared.

A token of a strong model costs many times more than one of a light model, so adding tokens up says little.
The unit here is one millionth of a US dollar at the provider's public price. The site calls it an Office dollar:
a million of them is one real dollar. The owner pays a plan, so this is a measure and not a bill.

Claude's program reports its own figure and that one is used. This table is for the rest, and for older work.
Sources: https://platform.claude.com/docs/en/about-claude/pricing and https://developers.openai.com/api/docs/pricing
"""
from datetime import date
import re

AS_OF = date(2026, 12, 31)
# Office dollars for each token: read for the first time, reused and written. The same figures as real dollars per million.
PRICES = {
    'claude-haiku-5-5': ('Haiku 5.5', .1, .01, .5),
    'claude-haiku-4-5': ('Haiku 4.5', 1, .1, 5),
    'claude-sonnet-5-6': ('Sonnet 5.6', 2, .1, 10),
    'claude-sonnet-5-5': ('Sonnet 5.5', 2, .1, 10),
    'claude-sonnet-5': ('Sonnet 5', 2, .2, 10),
    'claude-opus-5-6': ('Opus 5.6', 4, .2, 20),
    'claude-opus-5-5': ('Opus 5.5', 4, .2, 20),
    'claude-opus-5': ('Opus 5', 5, .5, 25),
    'claude-fable-5-2': ('Fable 5.2', 8, .2, 40),
    'claude-fable-5-1': ('Fable 5.1', 10, .25, 50),
    'gpt-6-luna': ('GPT-6 Luna', .1, .01, .5),
    'gpt-6.1-terra': ('GPT-6.1 Terra', 1, .05, 5),
    'gpt-6-sol': ('GPT-6 Sol', 2, .2, 10),
    'gpt-6.1-sol': ('GPT-6.1 Sol', 2, .1, 10),
    'gpt-6.2-sol': ('GPT-6.2 Sol', 2, .1, 10),
    'gpt-6-astra': ('GPT-6 Astra', 10, 1, 50),
    'gpt-6.2-astra': ('GPT-6.2 Astra', 8, .4, 40),
    'gpt-6.3-astra': ('GPT-6.3 Astra', 8, .4, 40),
    'gpt-5.6-luna': ('GPT-5.6 Luna', .2, .02, 1.2),
    'gpt-5.6-terra': ('GPT-5.6 Terra', 2, .2, 12),
    'gpt-5.6-sol': ('GPT-5.6 Sol', 5, .5, 30),
}
# What Claude's program accepts as a short name.
SHORT = {'haiku': 'claude-haiku-5-5', 'sonnet': 'claude-sonnet-5-6', 'opus': 'claude-opus-5-6', 'fable': 'claude-fable-5-2'}
# Each family keeps its place, and so its colour, in every chart.
FAMILIES = ('haiku', 'sonnet', 'opus', 'fable', 'luna', 'terra', 'sol', 'astra')


def find(model):
    """The entry of the table for a name such as "opus", or one with its date or its window size. Empty if unknown."""
    name = re.sub(r'\[.*\]$|-20\d{6}$', '', model.strip().lower())
    name = SHORT.get(name, name)
    return name if name in PRICES else ''


def label(model):
    return PRICES[find(model)][0] if find(model) else model or 'Unknown model'


def family(model):
    """Its place among the colours, from 1. Zero for a model of no known family."""
    return next((place for place, name in enumerate(FAMILIES, 1) if name in model.lower()), 0)


def provider(model):
    """Whose model it is. The first four families are Claude's."""
    place = family(model)
    if not place:
        return 'Claude' if 'claude' in model.lower() else 'ChatGPT' if 'gpt' in model.lower() else 'Another provider'
    return 'Claude' if place <= FAMILIES.index('fable') + 1 else 'ChatGPT'


def parts(model, read, reused, written):
    """The cost of reading, of reusing and of writing. None when there is no price for it."""
    if not find(model) or read is None:
        return None
    return tuple(price * count for price, count in zip(PRICES[find(model)][1:], (read, reused or 0, written or 0)))


def cost(model, read, reused, written):
    found = parts(model, read, reused, written)
    return None if found is None else round(sum(found))


def short(number):
    """A count that fits anywhere: 950, 12k, 1.2M."""
    number = int(number or 0)
    if number < 1000:
        return str(number)
    if number < 999_500:
        return f'{number / 1000:.1f}k' if number < 9950 else f'{number / 1000:.0f}k'
    return f'{number / 1_000_000:.1f}M'


def real(amount):
    """The same work in real dollars at public prices, to set it against what a subscription costs."""
    return f'${(amount or 0) / 1_000_000:,.2f}'


def dollars(amount):
    """Office dollars. The sign is their own, so that nobody takes them for a bill."""
    return f'D${short(amount)}'
