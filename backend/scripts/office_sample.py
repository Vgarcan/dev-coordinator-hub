"""Open Dev Office on loopback with invented data, to look at it or to test it in a browser.

    python scripts/office_sample.py            # prints an address that is already signed in
    python scripts/office_sample.py --empty    # the same, as a new installation
    python scripts/office_sample.py --month    # the same, after a month of work

It uses its own temporary database and drops the sign-in gate, so it only listens on 127.0.0.1.
"""
import argparse
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import random
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

TOKEN = 'the-sample-has-no-server-' + 'x' * 10  # The browser checks answer as if they were it.
BACKEND = Path(__file__).resolve().parents[1]
SETTINGS = '''
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
from pathlib import Path
from config.settings import *
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': Path(__file__).with_name('sample.sqlite3'),
    # Thrown away on exit, so it never waits for the disk.
    'OPTIONS': {'timeout': 20, 'transaction_mode': 'IMMEDIATE', 'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=OFF;'}}}
MIDDLEWARE = [name for name in MIDDLEWARE if name != 'config.access.AdminGate']
SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False
MFA_ENCRYPTION_KEY = 'A' * 43 + '='
TURNSTILE_SITE_KEY = TURNSTILE_SECRET_KEY = 'sample'
'''
ANSWER = '''Access is decided in **one place**: `shop/permissions.py`.

## How it works

1. Every request goes through `check_session`.
2. If the session has expired, it redirects to the sign-in page.
3. Management pages also require the `manager` role.

## What I would look at first

- `shop/api.py` does not use that check on the orders route.
- The session length is hard-coded in two files.

```
grep -n "check_session" -r shop/
```'''
CARD = {
    'summary': 'A small shop built with Django. It sells online and prepares orders in an internal panel.',
    'stack': ['Python 3.12', 'Django', 'PostgreSQL'],
    'commands': [{'name': 'Start', 'command': 'python manage.py runserver', 'source': 'README.md'},
                 {'name': 'Test', 'command': 'python manage.py test shop.orders shop.catalogue --keepdb', 'source': 'README.md'}],
    'layout': [{'path': 'shop/', 'purpose': 'The site and the panel.'}, {'path': 'docs/', 'purpose': 'Deployment notes.'}],
    'risks': ['The orders route does not check who is signed in.'],
    'questions': ['Does anyone else use the panel?'], 'next_steps': ['Add a test for the orders route.']}


NOTES = [
    {'summary': 'Orders are created in shop/orders.py and their state changes only in Order.advance. Nothing returns stock today.',
     'files': ['shop/orders.py:41', 'shop/stock.py:12', 'shop/tests/test_orders.py'], 'open': ['May a customer cancel after payment?']},
    {'summary': 'The script compresses every file again each night, even the ones that did not change.',
     'files': ['backup.sh:18', 'lib/pack.py:40'], 'open': []}]
TABLE = '''The **home page** is the slowest one: it asks the database once for every recipe.

| Page | Queries | Time | Reason |
|---|--:|--:|---|
| Home | 48 | 1.9 s | One query per recipe |
| Search | 12 | 0.6 s | No index on `title` |
| Recipe | 5 | 0.1 s | Fine as it is |

The change is one line in `blog/views.py`:

```python
recipes = Recipe.objects.select_related("author").prefetch_related("photos")[:20]
```'''
PLAN = '''Three small steps, each one easy to check:

1. Add a `cancelled` state to `Order.advance` in `shop/orders.py`.
2. Return the stock in `shop/stock.py` when it changes to that state.
3. Show the button only while the order is not paid.

**To decide:** may a customer cancel after paying? This plan assumes not.'''


def portrait(ground, skin, hair):
    """A drawn face, so that the sample shows nobody real."""
    from PIL import Image, ImageDraw
    picture = Image.new('RGB', (400, 400), ground)
    draw = ImageDraw.Draw(picture)
    draw.ellipse((60, 290, 340, 560), fill=hair)
    draw.rectangle((170, 220, 230, 310), fill=skin)
    draw.ellipse((112, 60, 288, 250), fill=hair)
    draw.ellipse((130, 92, 270, 272), fill=skin)
    for x in (172, 228):
        draw.ellipse((x - 9, 165, x + 9, 183), fill='#22304a')
    draw.arc((170, 185, 230, 235), 20, 160, fill='#22304a', width=7)
    out = BytesIO()
    picture.save(out, 'PNG')
    return out.getvalue()


BROKEN = (
    """The date is empty in your picture, and the form does not accept that: `blog/forms.py:24` asks for **Cooked on** although the page says it is optional.

The reader only sees "Something went wrong", so they cannot know what is missing.""",
    "Only there. The other two forms leave the date out, and both say which field is wrong.",
    """Two small changes:

1. `blog/forms.py:24`: let **Cooked on** stay empty.
2. `templates/recipe_form.html:18`: show the message of each field next to it.

Nothing else uses that date.""")


def recipes(width=390, height=640):
    """What an agent could show of its change: the list with the time of each recipe."""
    from PIL import Image, ImageDraw, ImageFont
    picture = Image.new('RGB', (width, height), '#f7f4ef')
    draw, font = ImageDraw.Draw(picture), ImageFont.load_default
    draw.rectangle((0, 0, width, 56), fill='#7a3b2e')
    draw.text((20, 16), 'Cooking blog', fill='#ffffff', font=font(22))
    for number, (name, time) in enumerate((('Lentil soup', '45 min'), ('Bread', ''), ('Rice with peas', '30 min'), ('Tomato salad', '10 min'))):
        top = 84 + number * 92
        draw.rounded_rectangle((20, top, width - 20, top + 72), 10, fill='#ffffff', outline='#dcd3ca', width=2)
        draw.text((38, top + 24), name, fill='#2b2523', font=font(20))
        draw.text((width - 110, top + 26), time, fill='#8a7f78', font=font(17))
    out = BytesIO()
    picture.save(out, 'PNG')
    return out.getvalue()


def screenshot():
    """What a reader could send: a page of the blog with an error on it."""
    from PIL import Image, ImageDraw, ImageFont
    picture = Image.new('RGB', (1180, 720), '#f7f4ef')
    draw, font = ImageDraw.Draw(picture), ImageFont.load_default
    draw.rectangle((0, 0, 1180, 76), fill='#7a3b2e')
    draw.text((40, 22), 'Cooking blog', fill='#ffffff', font=font(28))
    draw.text((60, 120), 'Add a recipe', fill='#2b2523', font=font(40))
    draw.rounded_rectangle((60, 196, 1120, 276), 10, fill='#f6d9d4', outline='#b4473a', width=2)
    draw.text((84, 220), 'Something went wrong. Your recipe was not saved.', fill='#8f2f24', font=font(26))
    for top, label, value in ((310, 'Title', 'Lentils with rice'), (430, 'Cooked on', ''), (550, 'Photo', 'lentils.jpg')):
        draw.text((60, top), label, fill='#5c534f', font=font(22))
        draw.rounded_rectangle((60, top + 34, 1120, top + 88), 8, fill='#ffffff', outline='#c9c0b8', width=2)
        draw.text((80, top + 48), value, fill='#2b2523', font=font(22))
    out = BytesIO()
    picture.save(out, 'PNG')
    return out.getvalue()


def fill(empty, month=False, seal='', demo=False):
    """Runs inside the sample's own process and database."""
    import django
    django.setup()
    from django.contrib.auth import SESSION_KEY, BACKEND_SESSION_KEY, HASH_SESSION_KEY
    from django.contrib.auth.models import User
    from django.contrib.sessions.backends.db import SessionStore
    from django.utils import timezone
    from runners import budgets, prices
    from runners.models import Account, Agent, Change, Criterion, Entry, FileNote, Goal, History, Job, JobEvent, Photo, Project, Relay, Runner, Trial, Undo, Variable, Work
    from runners.faces import square
    from runners.pictures import clean
    from runners.relays import snapshot
    from runners.roles import DEPARTMENTS, MANAGER, ROLES, model_for
    now = timezone.now()
    owner = User.objects.create_superuser('sample')
    session = SessionStore()
    session[SESSION_KEY], session[HASH_SESSION_KEY] = str(owner.pk), owner.get_session_auth_hash()
    session[BACKEND_SESSION_KEY] = 'django.contrib.auth.backends.ModelBackend'
    if seal:  # Its owner has just typed the phone code.
        session['settings_unlocked_until'] = now.timestamp() + 3600
    session.save()
    if not empty:
        home = Runner.objects.create(
            name='home', token_sha256=sha256(TOKEN.encode()).hexdigest(), version='0.20.0', seal=seal, last_seen=now + timedelta(days=1), max_minutes=30,
            timeout_minutes=15, checks=[{'name': 'git', 'problem': ''}],
            github={'repos': [{'name': 'sample/cooking-blog', 'private': False}, {'name': 'sample/newsletter', 'private': True}], 'ends': '2027-12-31', 'problem': ''},
            places={'folder': 'projects', 'existing': ['old-website', 'work/invoices', 'work/newsletter']},
            providers=[{'name': 'claude', 'version': '2.1.352', 'own': True, 'previous': '2.1.340', 'latest': '2.1.358', 'models': ['opus', 'sonnet', 'haiku'], 'sign_in': False},
                       {'name': 'codex', 'version': '0.180.0', 'own': True, 'previous': '', 'latest': '0.180.0', 'models': ['gpt-6.3-astra', 'gpt-6.2-sol', 'gpt-6-luna'], 'sign_in': True}])
        Runner.objects.create(name='workshop', token_sha256='1' * 64, version='0.3.0', last_seen=now - timedelta(hours=5),
                              providers=home.providers, checks=home.checks)
        claude = Account.objects.create(runner=home, name='personal', provider='claude', ready=True, in_file=True, model='sonnet', price=100,
                                        max_session=80, max_week=80, usage_at=now, usage=[
                                            {'kind': 'session', 'used': 32, 'resets': int((now + timedelta(hours=2)).timestamp())},
                                            {'kind': 'week', 'used': 61, 'resets': int((now + timedelta(days=3)).timestamp())}])
        chat = Account.objects.create(runner=home, name='chat', provider='codex', ready=True, price=20, max_session=80, max_week=80, usage_at=now, usage=[
            {'kind': 'session', 'used': 8, 'resets': int((now + timedelta(hours=4)).timestamp())},
            {'kind': 'week', 'used': 23, 'resets': int((now + timedelta(days=5)).timestamp())}])
        second = Account.objects.create(runner=home, name='studio', provider='codex')
        def position(project, role, post, account):
            return Agent.objects.create(project=project, name=role.title, account=account, post=post, model=model_for(role, account),
                                        effort=role.effort, instructions=role.instructions, purpose=role.purpose if post == 'head' else '')
        for name, account, text in (('Ana', claude, 'Explain things in simple words.'), ('Bruno', chat, 'Look for real bugs.'),
                                    ('Leo', second, '')):
            Agent.objects.create(name=name, account=account, instructions=text)
        shop, blog, tools = (Project.objects.create(runner=home, key='code/' + key, branch='main', commit='a1b2c3d' + '0' * 33, enabled=True)
                             for key in ('shop', 'cooking-blog', 'tools'))
        for project, account, keys in ((shop, claude, ('explorer', 'planner', 'security')), (blog, claude, ('writer',))):
            for key in keys:
                role = ROLES[key]
                Agent.objects.create(project=project, role=key, name=role.title, account=account, effort=role.effort,
                                     model=model_for(role, account), instructions=role.instructions)
        Project.objects.create(runner=home, key='code/experiments-with-quite-a-long-name', branch='main', commit='c' * 40)
        Project.objects.create(runner=home, key='code/photos', branch='main', commit='d' * 40)
        Project.objects.filter(pk=blog.pk).update(card=CARD, card_commit=blog.commit, card_at=now)

        def job(project, agent, account, state, age, **values):
            if values['kind'] == 'ask' and 'relay' not in values:  # A question is always the start of a thread.
                values |= {'step': 1, 'relay': Relay.objects.create(project=project, prompt=values['prompt'], requested_by='sample', managed=True, max_tokens=100_000, steps=[
                    {'agent': agent, 'account': account, 'model': values.get('model', ''), 'effort': values.get('effort', ''), 'instructions': '', 'part': 'direct'}])}
            item = Job.objects.create(project=project, agent=agent, account=account, state=state, requested_by='sample', **values)
            Job.objects.filter(pk=item.pk).update(
                created=now - age, started=now - age, finished=None if state in Job.OPEN else now - age + timedelta(seconds=94))
            return item
        job(tools, 'Bruno', 'chat', 'failed', timedelta(hours=4), kind='ask', error='limit', detail='usage limit reached',
            prompt='Find likely bugs in the code.')
        job(blog, 'Ana', 'personal', 'cancelled', timedelta(days=3), kind='ask', prompt='What does the “scripts” folder do?')
        job(shop, 'Ana', 'personal', 'done', timedelta(hours=2), kind='ask', result={'answer': ANSWER}, model='sonnet',
            tokens_in=11_800, tokens_cached=48_300, tokens_out=640, used_model='claude-sonnet-5-6',
            prompt='Where is it decided who can sign in?\nI want to add a new role.')
        job(blog, 'Ana', 'personal', 'done', timedelta(minutes=50), kind='card', result=CARD, commit=blog.commit,
            tokens_in=26_500, tokens_cached=130_000, tokens_out=1_900, used_model='claude-sonnet-5-6')
        def turns(project, names, prompt, max_tokens, **values):
            agents = [Agent.objects.filter(project__in=[shop], name=name).first() or Agent.objects.get(name=name) for name in names]
            return Relay.objects.create(project=project, prompt=prompt, requested_by='sample', max_tokens=max_tokens,
                                        steps=[snapshot(agent) for agent in agents], **values)
        plan = turns(shop, ('Explorer', 'Planner'), 'Plan how to let customers cancel an order.', 100_000)
        job(shop, 'Explorer', 'personal', 'done', timedelta(hours=5), kind='note', relay=plan, step=1, prompt=plan.prompt, model='haiku', effort='low',
            tokens_in=14_200, tokens_cached=22_000, tokens_out=900, used_model='claude-haiku-5-5', result=NOTES[0])
        job(shop, 'Planner', 'personal', 'done', timedelta(hours=4, minutes=55), kind='ask', relay=plan, step=2, prompt=plan.prompt, model='sonnet', effort='medium',
            tokens_in=9_600, tokens_cached=18_000, tokens_out=1_300, used_model='claude-sonnet-5-6', result={'answer': PLAN})
        review = turns(tools, ('Bruno', 'Ana'), 'Find what makes the backup script slow.', 50_000, review=True, hold='review')
        job(tools, 'Bruno', 'chat', 'done', timedelta(minutes=20), kind='note', relay=review, step=1, prompt=review.prompt,
            tokens_in=16_000, tokens_cached=9_000, tokens_out=700, used_model='gpt-6-luna', result=NOTES[1])

        def answered(action, **values):
            return {'action': action, 'answer': '', 'question': '', 'options': [], 'suggestion': '', 'department': '', 'hires': [], **values}
        for project in (shop, blog):
            manager, head = position(project, MANAGER, 'manager', claude), position(project, DEPARTMENTS['development'], 'head', claude)
            for agent, colours in ((manager, ('#cfe0f7', '#f0c6a0', '#5b3a29')), (head, ('#f3dcc3', '#a86f4b', '#1d1a1f'))):
                Photo.objects.create(agent=agent, image=square(BytesIO(portrait(*colours))), mark=agent.post)
        first, lead = ({**snapshot(agent), 'part': part} for agent, part in ((manager, 'manager'), (head, 'lead')))
        hired = [{'agent': name, 'account': 'personal', 'model': model, 'effort': ROLES[key].effort, 'instructions': '', 'part': 'worker', 'task': task}
                 for name, model, key, task in (('Explorer', 'haiku', 'explorer', 'Find every place that sends or schedules an email'),
                                                ('Reviewer', 'sonnet', 'reviewer', 'Check what happens when an address is wrong'))]

        def request(prompt, steps, **values):
            return Relay.objects.create(project=blog, prompt=prompt, requested_by='sample', managed=True, review=True, max_tokens=100_000,
                                        steps=steps, **values)

        def turn(relay, step, kind, result, age, tokens):
            plan = relay.steps[step - 1]
            return job(blog, plan['agent'], 'personal', 'done', age, kind=kind, relay=relay, step=step, prompt=relay.prompt, model=plan['model'], effort=plan['effort'],
                       tokens_in=tokens, tokens_cached=tokens // 2, tokens_out=tokens // 20, used_model={'haiku': 'claude-haiku-5-5', 'sonnet': 'claude-sonnet-5-6'}[plan['model']], result=result)
        table = request('Which pages of the blog are the slowest, and why?', [first, lead, {**hired[0], 'task': 'Find the slow queries'}, lead])
        turn(table, 1, 'manage', answered('assign', department='Development'), timedelta(minutes=44), 2_100)
        turn(table, 2, 'lead', answered('hire', hires=[{'who': 'Explorer', 'task': 'Find the slow queries'}]), timedelta(minutes=42), 5_400)
        turn(table, 3, 'note', {'summary': 'The home page asks the database once per recipe.', 'files': ['blog/views.py:31'], 'open': []}, timedelta(minutes=39), 8_300)
        turn(table, 4, 'lead', answered('answer', answer=TABLE), timedelta(minutes=36), 6_200)
        broken = request('Adding a recipe fails with this error.', [first, lead, {**hired[1], 'part': 'direct', 'task': ''}, lead])
        broken.pictures.create(**clean(BytesIO(screenshot())))
        turn(broken, 1, 'manage', answered('assign', department='Development'), timedelta(minutes=33), 2_000)
        turn(broken, 2, 'lead', answered('answer', answer=BROKEN[0]), timedelta(minutes=31), 7_100)
        said = [Entry.objects.create(project=blog, relay=broken, kind='comment', author='sample', text=text, read=now) for text in ('@Reviewer does the same happen in other forms?', 'Good. What would you change?')]
        for number, (kind, age) in enumerate((('ask', 28), ('lead', 25))):
            broken.steps[number + 2]['entry'], broken.round = said[number].pk, number + 2
            broken.save()
            Entry.objects.filter(pk=said[number].pk).update(created=now - timedelta(minutes=age, seconds=8))
            turn(broken, number + 3, kind, answered('answer', answer=BROKEN[number + 1]) if kind == 'lead' else {'answer': BROKEN[number + 1]}, timedelta(minutes=age), 5_200)
        ask = request('Let readers save their favourite recipes.', [first, lead, lead], hold='question')
        turn(ask, 1, 'manage', answered('assign', department='Development'), timedelta(minutes=16), 2_000)
        turn(ask, 2, 'lead', answered('ask', question='Should readers need an account to save recipes?', options=['Yes, with an account', 'No, keep them on the device'],
                                      suggestion='Keep them on the device. It is simpler and stores no personal data.'), timedelta(minutes=14), 6_800)
        Entry.objects.create(project=blog, relay=ask, kind='question', author='Development', text='Should readers need an account to save recipes?',
                             options=['Yes, with an account', 'No, keep them on the device'], suggestion='Keep them on the device. It is simpler and stores no personal data.')
        Agent.objects.filter(pk=head.pk).update(level='works')
        made = request('Show how long each recipe takes.', [first, lead, {**lead, 'fix': True}], hold='change')
        turn(made, 1, 'manage', answered('assign', department='Development'), timedelta(minutes=13), 1_800)
        turn(made, 2, 'lead', answered('answer', answer='Each recipe has its time now, and the list shows it.'), timedelta(minutes=12), 9_400)
        last = turn(made, 3, 'lead', answered('answer', answer='The list failed for recipes without a time. They show nothing now, and there is a test for it.'), timedelta(minutes=10), 6_300)
        for name, width in (('list', 390), ('list-computer', 900)):
            made.pictures.create(job=last, name=name, **clean(BytesIO(recipes(width))))
        Work.objects.create(relay=made, job=last, branch=f'agents/{made.number}', base='a' * 40, commit='b' * 40, title='Show how long each recipe takes', moved=now,
                            test={'command': 'python manage.py test', 'ok': True, 'before': False, 'seconds': 14, 'tail': 'Found 23 tests.\n.......................\nRan 23 tests in 11.402s\n\nOK'}, files=[
                                {'path': 'blog/models.py', 'state': 'changed', 'added': 1, 'removed': 0, 'binary': False,
                                 'patch': '@@ -8,6 +8,7 @@ class Recipe(models.Model):\n     title = models.CharField(max_length=120)\n     steps = models.TextField()\n+    minutes = models.PositiveIntegerField(null=True, blank=True)\n     created = models.DateTimeField(auto_now_add=True)\n'},
                                {'path': 'blog/templates/blog/list.html', 'state': 'changed', 'added': 2, 'removed': 1, 'binary': False,
                                 'patch': '@@ -4,5 +4,6 @@\n {% for recipe in recipes %}\n-  <h2>{{ recipe.title }}</h2>\n+  <h2>{{ recipe.title }}{% if recipe.minutes %}\n+    <small>{{ recipe.minutes }} min</small>{% endif %}</h2>\n {% endfor %}\n'},
                                {'path': 'blog/tests.py', 'state': 'changed', 'added': 5, 'removed': 0, 'binary': False,
                                 'patch': "@@ -40,3 +40,8 @@ class ListTests(TestCase):\n         self.assertContains(page, 'Lentil soup')\n+\n+    def test_a_recipe_without_time(self):\n+        Recipe.objects.create(title='Bread')\n+        page = self.client.get('/')\n+        self.assertNotContains(page, 'None min')\n"}])
        plan = request('Send a weekly email with the new recipes.', [first, lead, *hired, lead], hold='plan')
        turn(plan, 1, 'manage', answered('assign', department='Development'), timedelta(minutes=9), 1_900)
        turn(plan, 2, 'lead', answered('hire', hires=[{'who': step['agent'], 'task': step['task']} for step in hired]), timedelta(minutes=7), 5_900)
        Entry.objects.create(project=blog, relay=table, kind='decision', author='Development', text='Images keep their original size on the server.')
        for path, about in (('blog/views.py', 'Lists recipes; the home page asks once per recipe.'), ('blog/models.py', 'Recipe, Photo and Tag.'), ('README.md', 'How to start and test the blog.')):
            FileNote.objects.create(project=blog, path=path, blob='0' * 40, about=about)
        def change(number, parents, hours, subject, helpers=(), unsent=False):
            return {'id': f'{number:x}' * 20, 'parents': [f'{item:x}' * 20 for item in parents], 'time': int((now - timedelta(hours=hours)).timestamp()),
                    'author': 'Sam', 'helpers': list(helpers), 'subject': subject, 'unsent': unsent}

        def branch(name, number, ahead, behind=0, unsent=0, inside='', here=True):
            return {'name': name, 'commit': f'{number:x}' * 20, 'here': here, 'ahead': ahead, 'behind': behind, 'unsent': unsent, 'inside': inside}
        History.objects.create(project=blog, mark='sample', seen=now, data={
            'branch': 'weekly-email', 'base': 'main', 'base_commit': f'{0xa7:x}' * 20, 'remote': 'GitHub', 'changed': 2, 'more': True,
            'branches': [branch('weekly-email', 0xa9, 3, 1, unsent=1), branch('email-template', 0xa8, 2, 1, inside='weekly-email'), branch('main', 0xa7, 0),
                         branch('faster-home', 0xa4, 1, 3, here=False), branch('search-index', 0xa5, 0)],
            'commits': [change(0xa9, [0xa8], 1, 'Send the email on Fridays', ['Claude Sonnet'], True), change(0xa8, [0xa6], 5, 'Write the email template', ['Claude Haiku']),
                        change(0xa7, [0xa3, 0xa5], 7, 'Join the search index'), change(0xa6, [0xa3], 26, 'Collect the recipes of the week'),
                        change(0xa5, [0xa2], 28, 'Add an index to the search', ['Claude Sonnet']), change(0xa4, [0xa2], 30, 'Ask for all recipes at once'),
                        change(0xa3, [0xa2], 50, 'Correct a date on the home page'), change(0xa2, [0xa1], 75, 'Show the author of each recipe'), change(0xa1, [], 99, 'Start the blog')]})
        Project.objects.filter(pk=blog.pk).update(changeable=True, branch='weekly-email', dirty=True, test_command='python manage.py test')
        Undo.objects.create(project=blog, kind='one', commit=f'{0xa8:x}' * 20, subject='Write the email template', user='sample', state='seen', moved=now, seen={
            'mark': '0' * 64, 'branch': 'weekly-email', 'unsaved': 2, 'more': 0, 'files': [
                {'path': 'emails/templates/weekly.html', 'state': 'gone', 'added': 0, 'removed': 4, 'binary': False, 'clash': False,
                 'patch': '@@ -1,4 +0,0 @@\n-<h1>Recipes of the week</h1>\n-{% for recipe in recipes %}\n-  <p>{{ recipe.title }}</p>\n-{% endfor %}\n'},
                {'path': 'emails/send.py', 'state': 'changed', 'added': 1, 'removed': 2, 'binary': False, 'clash': True,
                 'patch': '@@ -12,5 +12,4 @@ def send(reader):\n     recipes = latest(reader)\n-    body = render("weekly.html", {"recipes": recipes})\n-    deliver(reader.email, "Recipes of the week", body)\n+    deliver(reader.email, "Recipes of the week", plain(recipes))\n     reader.seen(recipes)\n'},
                {'path': 'static/email/header.png', 'state': 'gone', 'added': 0, 'removed': 0, 'binary': True, 'clash': False, 'patch': ''}]})
        for number, (project, title, state, why, criteria) in enumerate((
                (blog, 'Readers come back every week', 'active', 'Most of them visit once and forget the blog.',
                 (('An email goes out every Friday', True), ('They can stop it with one tap', False), ('It never sends the same recipe twice', False))),
                (blog, 'The home page opens in under a second', 'planned', '', (('One query for all the recipes', False), ('Measured on a phone', False))),
                (blog, 'Search finds recipes by ingredient', 'done', '', (('It has an index', True),)),
                (shop, 'Customers can cancel an order', 'active', '', (('Only before paying', False), ('The stock comes back', False)))), 1):
            goal = Goal.objects.create(project=project, title=title, state=state, why=why, position=number, finished=now if state == 'done' else None)
            Criterion.objects.bulk_create(Criterion(goal=goal, text=text, met=now if met else None) for text, met in criteria)
        Relay.objects.filter(project=blog, prompt__startswith='Send a weekly').update(goal=Goal.objects.first())
        Entry.objects.create(project=blog, kind='question', author='sample', text='In which languages will the blog be?', options=['Only in English', 'English and Spanish'],
                             suggestion='Only in English until readers ask for more.')
        running = job(shop, 'Security', 'personal', 'running', timedelta(minutes=1), kind='ask', model='opus', effort='high',
                      prompt='Review the security: exposed keys, permissions and unvalidated input.')
        for number, text in enumerate(('Copy ready (a1b2c3d)', 'Reads README.md', 'Reads shop/permissions.py')):
            JobEvent.objects.create(job=running, seq=number, text=text)
        Change.objects.create(user='sample', text='Project code/shop enabled.')
        if demo:  # The public demo also shows keys: invented ones, of course.
            Project.objects.filter(pk=blog.pk).update(held={'PAYMENTS_KEY': ['api.example.com'], 'MAIL_PASSWORD': ['mail.example.com:465']})
            tests = {'PAYMENTS_KEY': 'sandbox', 'MAIL_PASSWORD': '', 'SEND_EMAILS': 'no'}  # Without a test value, agents only know the name.
            for name, test in tests.items():
                Variable.objects.create(project=blog, name=name, test=test, moved=now)
            Trial.objects.create(project=blog, branch=f'agents/{made.number}', commit='b' * 40, title='Show how long each recipe takes', command='python manage.py test',
                                 given={name: test for name, test in sorted(tests.items()) if test}, state='done', ok=True, user='sample', moved=now,
                                 said={'seconds': 16, 'tail': 'Found 24 tests.\n........................\nRan 24 tests in 12.118s\n\nOK', 'hosts': ['api.example.com'], 'refused': ['tracker.example.net']})
        if month:
            chance = random.Random(4)  # Always the same month.
            for number in range(190):  # The last 120 are older, from when each plan gave more. Only the trend shows them.
                project, agent, account, model, effort = chance.choice((
                    (blog, 'Project manager', 'personal', 'claude-haiku-5-5', .2), (blog, 'Development', 'personal', 'claude-sonnet-5-6', 1), (blog, 'Explorer', 'personal', 'claude-haiku-5-5', 1),
                    (shop, 'Planner', 'personal', 'claude-sonnet-5-6', 1), (shop, 'Security', 'personal', 'claude-opus-5-6', 1.3), (tools, 'Bruno', 'chat', 'gpt-6-luna', 1), (tools, 'Bruno', 'chat', 'gpt-6.2-sol', 1)))
                tokens = round(chance.randint(6_000, 40_000) * effort)
                spent = prices.cost(model, tokens, tokens * 3, tokens // 12)
                used = chance.randint(5, 60)
                moved = spent / (45_000 if 'opus' in model else 60_000 if 'claude' in model else 20_000) / (1 if number < 70 else 1.6)
                job(project, agent, account, chance.choices(('done', 'failed'), (9, 1))[0], timedelta(days=chance.random() * 29 + (0 if number < 70 else 29 + chance.random() * 21), hours=6), kind='ask', used_model=model,
                    prompt=chance.choice(('Where is the discount worked out?', 'Check the form for mistakes.', 'Why does the test of the cart fail?', 'Write the notes of this version.')),
                    result={'answer': 'It is in `shop/cart.py`.'}, tokens_in=tokens, tokens_cached=tokens * 3, tokens_out=tokens // 12, accepted=chance.choice((True, True, False, None)),
                    plan={'session': [used, used + int(moved + chance.random())], 'week': [used, used + int(moved / 9 + chance.random())]})
        for item in Job.objects.filter(tokens_in__isnull=False):
            Job.objects.filter(pk=item.pk).update(cost=prices.cost(item.ran_on, item.tokens_in, item.tokens_cached, item.tokens_out))
        for relay in Relay.objects.all():  # Everything happened before now, in its order.
            jobs = relay.jobs.order_by('created')
            began, last = jobs[0].created, jobs.last()
            Relay.objects.filter(pk=relay.pk).update(created=began - timedelta(seconds=5), moved=last.finished or last.created)
            relay.entries.exclude(kind='comment').update(created=last.finished or last.created)
        # All read but two answers.
        Job.objects.filter(finished__isnull=False).exclude(prompt__startswith='Which pages').exclude(prompt__startswith='Where is it').update(read=now)
        Job.objects.filter(used_model='gpt-6-luna').update(account='studio')  # Two accounts of the same provider.
        if month:  # One with room, one nearly used and one without a budget.
            for project, part in ((shop, .45), (blog, .88)):
                Project.objects.filter(pk=project.pk).update(weekly=round(budgets.of([project])[project.pk]['spent'] / part, -4) or 500_000)
    print('SESSION ' + session.session_key)


@contextmanager
def office(port=0, empty=False, month=False, seal='', demo=False, folder=False):
    """Yield the address and the session cookie of a disposable Dev Office, and with folder also where it keeps its database."""
    if not port:
        import socket
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
    with TemporaryDirectory() as place:
        Path(place, 'sample_settings.py').write_text(SETTINGS)
        env = {'PATH': os.environ['PATH'], 'PYTHONPATH': f'{place}{os.pathsep}{BACKEND}', 'DJANGO_SETTINGS_MODULE': 'sample_settings',
               'DJANGO_SECRET_KEY': secrets.token_urlsafe(48), 'DJANGO_DEBUG': '1', 'DJANGO_ALLOWED_HOSTS': '127.0.0.1'}

        def run(*command):
            return subprocess.run([sys.executable, *command], cwd=BACKEND, env=env, check=True, capture_output=True, text=True).stdout
        run('manage.py', 'migrate', '--noinput')
        session = run(__file__, '--fill', *(['--empty'] if empty else []), *(['--month'] if month else []), *(['--seal', seal] if seal else []), *(['--demo'] if demo else [])).split('SESSION ')[1].strip()
        server = subprocess.Popen([sys.executable, 'manage.py', 'runserver', f'127.0.0.1:{port}', '--noreload'],
                                  cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        address = f'http://127.0.0.1:{port}'
        try:
            for _ in range(100):
                try:
                    urlopen(address + '/accounts/login/', timeout=2).close()
                    break
                except HTTPError:
                    raise
                except (URLError, OSError):
                    if server.poll() is not None:
                        raise RuntimeError('The sample server did not start')
                    time.sleep(.1)
            yield (address, session, Path(place) / 'sample.sqlite3') if folder else (address, session)
        finally:
            server.terminate()
            server.wait(10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--empty', action='store_true', help='as a new installation')
    parser.add_argument('--month', action='store_true', help='after a month of work')
    parser.add_argument('--seal', default='', help='what closes a key for its server')
    parser.add_argument('--demo', action='store_true', help='with what only the public demo shows')
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--fill', action='store_true', help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.fill:
        fill(options.empty, options.month, options.seal, options.demo)
    else:
        with office(options.port, options.empty, options.month) as (address, session):
            print(f'{address}\nCookie: sessionid={session}\nCtrl+C to stop')
            try:
                time.sleep(86400)
            except KeyboardInterrupt:
                pass
