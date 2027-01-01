"""Help buttons, short ages and safe formatting of what agents write."""
import re

from django import template
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.text import slugify
from markdown_it import MarkdownIt
import nh3

from .. import budgets, faces, prices
from ..glossary import TERMS
from ..models import Logo

register = template.Library()
# Pictures are off: loading one would tell its server that the owner is reading.
MARKDOWN = MarkdownIt('commonmark', {'html': False, 'breaks': True}).enable(['table', 'strikethrough']).disable('image')
TAGS = {'p', 'br', 'h3', 'h4', 'strong', 'em', 's', 'code', 'pre', 'ul', 'ol', 'li', 'blockquote', 'hr', 'a',
        'table', 'thead', 'tbody', 'tr', 'th', 'td'}
ATTRIBUTES = {'a': {'href', 'target'}, 'ol': {'start'}, 'th': {'align'}, 'td': {'align'}}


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


@register.simple_tag(takes_context=True)
def badge(context, spot, words='waiting for you'):
    """How many things wait behind a button or a tab. It is always in the page, so that it can appear by itself. See needs.py."""
    needs = context.get('needs')
    number = needs.at(spot) if needs else 0
    return format_html('<b class="dc-badge" data-badge="{}"{}>{}<span class="dc-aside"> {}</span></b>', spot, '' if number else mark_safe(' hidden'),
                       number if number < 100 else '99+', words)


@register.filter
def lit(needs, thing):
    """Whether this row is one of the things that wait."""
    return bool(needs) and needs.lit(thing)


@register.simple_tag(takes_context=True)
def brand(context, account, provider='', alone=False):
    """The logo the owner gave an account, or a plain mark of its provider. Say `alone` where no text names the provider."""
    request = context.get('request')
    logos = getattr(request, 'account_logos', None)
    if logos is None:
        logos = dict(Logo.objects.values_list('account_id', 'mark'))
        if request:
            request.account_logos = logos  # One query for the whole page.
    name = account.maker if account else provider
    words = f'{name}, {account.name} account' if alone and account else ''
    if account and account.pk in logos:
        return format_html('<img class="rn-brand" src="{}?v={}" alt="{}" title="{}" width="20" height="20">',
                           reverse('runners:account-logo', args=[account.pk]), logos[account.pk], words, words or name)
    return format_html('<span class="rn-brand rn-brand-{}" title="{}" {}>{}</span>', slugify(name), words or name,
                       format_html('role="img" aria-label="{}"', words) if words else mark_safe('aria-hidden="true"'), {'Claude': 'C', 'ChatGPT': 'G'}.get(name, '?'))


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
def moment(time):
    """When something was said: only the hour if it was today."""
    time = timezone.localtime(time)
    return date_format(time, 'H:i' if time.date() == timezone.localdate() else 'j M, H:i' if time.year == timezone.localdate().year else 'j M Y, H:i')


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


def markdown(text, lead=None):
    """Turn Markdown into HTML. The text is not trusted: its own HTML stays as text, and only these tags pass.

    ``lead`` says which page of this site shows the file that a link of the project points to.
    """
    tokens = MARKDOWN.parse(str(text))
    for token in [item for row in tokens for item in (row, *(row.children or ()))]:
        if token.type in ('heading_open', 'heading_close'):
            token.tag = 'h3' if token.tag in ('h1', 'h2', 'h3') else 'h4'
        elif token.type == 'link_open':
            link = str(token.attrGet('href'))
            if link.startswith(('https://', 'http://')):
                token.attrs = {'href': link, 'target': '_blank'}
            else:
                here = lead and lead(link)
                token.attrs = {'href': here} if here else {}  # Otherwise, a path of the project leads nowhere from here.
        elif token.type in ('th_open', 'td_open') and token.attrs:
            token.attrs = {'align': str(token.attrGet('style')).rpartition(':')[2]}
    return mark_safe(nh3.clean(MARKDOWN.renderer.render(tokens, MARKDOWN.options, {}), tags=TAGS, attributes=ATTRIBUTES,
                               url_schemes={'https', 'http'}, link_rel='noopener noreferrer nofollow'))


@register.filter
def rich(text):
    """What an agent writes."""
    return markdown(text)
