"""Long lists: one page at a time, with the total in sight. The address says the page, the search and what is open."""
from uuid import UUID

from django.core.paginator import Paginator


def page(request, found, size=20, before=None):
    """One page of a list. `before` is how many items come before the one the address names, when it names no page."""
    return Paginator(found, size).get_page(request.GET.get('page') or (before or 0) // size + 1)


def words(request):
    """What the person is looking for."""
    return request.GET.get('q', '').strip()[:100]


def key(request, name):
    """The item the address names, when it has the shape of one."""
    try:
        return UUID(request.GET.get(name, ''))
    except ValueError:
        return None


def number(request, name):
    value = request.GET.get(name, '')
    return int(value) if value.isascii() and value.isdigit() and len(value) < 10 else None
