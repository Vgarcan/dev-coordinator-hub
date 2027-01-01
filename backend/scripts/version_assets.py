"""Pin local resources to their content so releases survive browser caches.

Run with --write after changing assets. The default checks committed references.
"""
import argparse
import hashlib
from itertools import chain
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / 'backend/dashboard/static/dashboard'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def updates():
    demo = STATIC / 'js/demo.js'
    source = demo.read_text()
    revised = re.sub(r"(fetch\('\.\./backend/dashboard/static/dashboard/data/workspace.json)(?:\?v=[a-f0-9]+)?(')",
                     lambda match: match[1] + '?v=' + digest(STATIC / 'data/workspace.json') + match[2], source)
    yield demo, source, revised
    # The JS digest must use the revised JSON reference during a write pass.
    for path in (ROOT / 'docs/demo.html', ROOT / 'backend/templates/base.html'):
        source = path.read_text()
        def version(match):
            asset = STATIC / match['asset']
            content = revised.encode() if asset == demo else asset.read_bytes()
            return match['prefix'] + '?v=' + hashlib.sha256(content).hexdigest()[:12]
        pattern = r"(?P<prefix>(?:backend/dashboard/static/dashboard/|\{% static 'dashboard/)(?P<asset>(?:css|js)/[\w.-]+\.(?:css|js))(?:' %\})?)(?:\?v=[a-f0-9]+)?"
        yield path, source, re.sub(pattern, version, source)


def runner_updates():
    """The private site adds its own styles and icon to the shared files."""
    folder = ROOT / 'backend/runners/static/runners'
    path = ROOT / 'backend/templates/base.html'
    source = path.read_text()
    yield path, source, re.sub(
        r"(\{% static 'runners/([\w.-]+)' %\})(?:\?v=[a-f0-9]+)?",
        lambda match: match[1] + '?v=' + digest(folder / match[2]), source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    options = parser.parse_args()
    stale = []
    for path, source, revised in chain(updates(), runner_updates()):  # One at a time: both may write the same page.
        if source != revised:
            stale.append(str(path.relative_to(ROOT)))
            if options.write:
                path.write_text(revised)
    if stale and not options.write:
        parser.exit(1, 'Asset references need --write in ' + ', '.join(stale) + '\n')
    print('Asset references ' + ('updated.' if options.write else 'match their content.'))


if __name__ == '__main__':
    main()
