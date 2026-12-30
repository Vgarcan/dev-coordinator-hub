"""Help buttons, short ages and safe formatting of what agents write."""
import re

from django import template
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from ..glossary import TERMS

register = template.Library()


@register.simple_tag
def why(key, word=''):
    """A "?" button. Its sheet is in the base template, so it works without JavaScript.

    Inside a sentence, pass its last word: the button then never starts a line on its own.
    """
    button = format_html('<button type="button" class="why" popovertarget="help-{}" aria-label="Explain: {}">?</button>',
                         key, TERMS[key][0])
    return format_html('<span class="nowrap">{}{}</span>', word, button) if word else button


@register.filter
def ago(moment):
    """A short age that fits in a list on a phone."""
    seconds = (timezone.now() - moment).total_seconds()
    if seconds < 60:
        return 'just now'
    if seconds < 3600:
        return f'{int(seconds // 60)} min ago'
    if seconds < 86400:
        return f'{int(seconds // 3600)} h ago'
    if seconds < 172800:
        return 'yesterday' if timezone.localdate(moment) == timezone.localdate() - timezone.timedelta(days=1) else '1 day ago'
    return date_format(timezone.localtime(moment), 'j M' if moment.year == timezone.now().year else 'j M Y')


@register.filter
def short(number):
    """A count of tokens that fits anywhere: 950, 12k, 1.2M."""
    number = int(number or 0)
    if number < 1000:
        return str(number)
    if number < 999_500:
        return f'{number / 1000:.1f}k' if number < 9950 else f'{number / 1000:.0f}k'
    return f'{number / 1_000_000:.1f}M'


@register.filter
def plain(text):
    """The words of an answer without its Markdown signs, for a one-line preview."""
    return ' '.join(re.sub(r'^\s*(#{1,6}|[-*•]|```\w*)\s*|[*`]{1,3}', '', line) for line in str(text)[:600].splitlines()).strip()


@register.filter
def rich(text):
    """Format the little Markdown agents use. Everything is escaped before any tag is added."""
    out, items, kind, code = [], [], '', None

    def inline(line):
        parts = re.split(r'(`[^`]+`)', line)
        return ''.join(f'<code>{part[1:-1]}</code>' if len(part) > 2 and part[0] == part[-1] == '`' else
                       re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', part) for part in parts)

    def close():
        nonlocal items
        if items:
            out.append(f'<{kind}>' + ''.join(f'<li>{item}</li>' for item in items) + f'</{kind}>')
            items = []

    for raw in escape(str(text)).splitlines():
        line = raw.strip()
        if line.startswith('```'):
            close()
            if code is None:
                code = []
            else:
                out.append('<pre>' + '\n'.join(code) + '</pre>')
                code = None
        elif code is not None:
            code.append(raw)
        elif match := re.match(r'([-*•]|\d{1,3}[.)])\s+(.+)', line):
            found = 'ol' if match[1][0].isdigit() else 'ul'
            if found != kind:
                close()
            kind = found
            items.append(inline(match[2]))
        else:
            close()
            if match := re.match(r'#{1,6}\s+(.+)', line):
                out.append(f'<h3>{inline(match[1])}</h3>')
            elif line:
                out.append(f'<p>{inline(line)}</p>')
    close()
    if code:
        out.append('<pre>' + '\n'.join(code) + '</pre>')
    return mark_safe(''.join(out))
