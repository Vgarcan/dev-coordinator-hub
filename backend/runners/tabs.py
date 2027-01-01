"""The tabs of the long pages. Each one has its own address, so it can be saved or reloaded and needs no JavaScript."""
from urllib.parse import urlencode

from django.urls import reverse


def chosen(request, titles):
    """The tab in the address, or the first one."""
    wanted = request.GET.get('tab', '')
    return wanted if wanted in titles else next(iter(titles))


def row(address, titles, current, hints=None, spot='', **keep):
    """What the template draws. The first tab is the page itself. `keep` is what the other tabs should remember. `spot` is where needs.py counts them."""
    found, first = [], next(iter(titles))
    for key, title in titles.items():
        words = urlencode({name: value for name, value in {'tab': '' if key == first else key, **keep}.items() if value})
        found.append({'title': title, 'url': address + (words and '?' + words), 'on': key == current, 'hint': (hints or {}).get(key, ''), 'spot': spot and f'{spot}:{key}'})
    return found


PROJECT = {'overview': 'Overview', 'team': 'Team', 'knowledge': 'Knowledge', 'files': 'Files', 'history': 'History'}
PAGES = ('files', 'history')  # These have a page of their own, with the same tabs.


def of_project(project, current):
    found = row(reverse('runners:project', args=[project.pk]), PROJECT, current, spot=f'project:{project.pk}')
    for item, key in zip(found, PROJECT):
        if key in PAGES:
            item['url'] = reverse(f'runners:{key}', args=[project.pk])
    return found


def project_page(pk, tab):
    return reverse('runners:project', args=[pk]) + f'?tab={tab}'
