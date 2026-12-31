"""Help buttons, short ages and safe formatting of what agents write."""
import re

from django import template
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from markdown_it import MarkdownIt
import nh3

from .. import budgets, faces, prices
from ..glossary import TERMS

register = template.Library()
# Pictures are off: loading one would tell its server that the owner is reading.
MARKDOWN = MarkdownIt('commonmark', {'html': False, 'breaks': True}).enable(['table', 'strikethrough']).disable('image')
TAGS = {'p', 'br', 'h3', 'h4', 'strong', 'em', 's', 'code', 'pre', 'ul', 'ol', 'li', 'blockquote', 'hr', 'a',
        'table', 'thead', 'tbody', 'tr', 'th', 'td'}
ATTRIBUTES = {'a': {'href'}, 'ol': {'start'}, 'th': {'align'}, 'td': {'align'}}


@register.simple_tag
def why(key, word=''):
    """A "?" button. Its sheet is in the base template, so it works without JavaScript.

    Inside a sentence, pass its last word: the button then never starts a line on its own.
    """
    button = format_html('<button type="button" class="why" popovertarget="help-{}" aria-label="Explain: {}">?</button>',
                         key, TERMS[key][0])
    return format_html('<span class="nowrap">{}{}</span>', word, button) if word else button


@register.simple_tag(takes_context=True)
def face(context, name, project, style='rn-face', words=''):
    """The photo of who is speaking, or their initial. The name is always written next to it, so readers skip it."""
    request = context.get('request')
    photos = getattr(request, 'agent_photos', None)
    if photos is None:
        photos = faces.known()
        if request:
            request.agent_photos = photos  # One query for the whole page.
    found = faces.find(photos, project, name)
    if found:
        return format_html('<img class="{} rn-photo" src="{}?v={}" alt="" width="36" height="36">', style,
                           reverse('runners:agent-photo', args=[found[0]]), found[1])
    return format_html('<span class="{}" aria-hidden="true">{}</span>', style, words or (name or '?')[:1].upper())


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


register.filter('short', prices.short)
register.filter('dollars', prices.dollars)
register.filter('real', prices.real)
register.filter('typed', budgets.typed)


@register.filter
def spent(item):
    """What a step, or the week of an agent, cost. Its tokens when no price is known, and nothing when neither is."""
    cost, tokens = (item.get('cost'), item.get('tokens')) if isinstance(item, dict) else (item.cost, item.tokens)
    return prices.dollars(cost) if cost else f'{prices.short(tokens)} tokens' if tokens else ''


@register.filter
def plain(text):
    """The words of an answer without its Markdown signs, for a one-line preview."""
    lines = [line for line in str(text)[:600].splitlines() if not re.fullmatch(r'[\s|:-]*', line)]
    lines = [line for line in lines if not line.lstrip().startswith('|')] or lines  # A table says little in one line.
    return ' '.join(' '.join(re.sub(r'^\s*(#{1,6}|[-*•]|```\w*)(?:\s|$)|[*`]{1,3}|\|', lambda sign: ' ' if '|' in sign[0] else '', line)
                             for line in lines).split())


@register.filter
def rich(text):
    """Turn an agent's Markdown into HTML. The text is not trusted: its own HTML stays as text, and only these tags pass."""
    tokens = MARKDOWN.parse(str(text))
    for token in [item for row in tokens for item in (row, *(row.children or ()))]:
        if token.type in ('heading_open', 'heading_close'):
            token.tag = 'h3' if token.tag in ('h1', 'h2', 'h3') else 'h4'
        elif token.type == 'link_open' and not str(token.attrGet('href')).startswith(('https://', 'http://')):
            token.attrs = {}  # A path of the project leads nowhere from here.
        elif token.type in ('th_open', 'td_open') and token.attrs:
            token.attrs = {'align': str(token.attrGet('style')).rpartition(':')[2]}
    return mark_safe(nh3.clean(MARKDOWN.renderer.render(tokens, MARKDOWN.options, {}), tags=TAGS, attributes=ATTRIBUTES,
                               url_schemes={'https', 'http'}, link_rel='noopener noreferrer nofollow',
                               set_tag_attribute_values={'a': {'target': '_blank'}}))
