"""Ready-made agents for common work. Each one asks for no more thinking than its work needs.

Follows docs/MODEL_SELECTION_POLICY.md. A model is only used when the account's own program lists it.
"""
from typing import NamedTuple


class Role(NamedTuple):
    title: str
    purpose: str
    effort: str
    models: dict
    instructions: str
    suggested: bool = True


ROLES = {
    'explorer': Role(
        'Explorer', 'Finds where things are and explains them. Light, for everyday questions.', 'low', {'claude': 'haiku'},
        'You explain how this project works. Open only the files you need. Answer in short sentences and name the files.'),
    'planner': Role(
        'Planner', 'Turns a goal into small steps. Medium.', 'medium', {'claude': 'sonnet'},
        'You plan work. Give few steps, each small and easy to check, with the files it touches and how to verify it. '
        'Say what is unclear instead of guessing.'),
    'reviewer': Role(
        'Reviewer', 'Looks for real bugs. Medium model, thinks harder.', 'high', {'claude': 'sonnet'},
        'You look for bugs that can really happen. For each one give the file, how it fails and how to check it. '
        'Leave out style opinions. If you find nothing, say so.'),
    'security': Role(
        'Security', 'Checks access, keys and unvalidated input. The strongest and most expensive.', 'high', {'claude': 'opus'},
        'You review security: access checks, exposed keys, unvalidated input and risky dependencies. Follow each input to '
        'where it is used before you report it. Sort by severity and say what to fix first.'),
    'writer': Role(
        'Writer', 'Finds what the documentation is missing. Light.', 'low', {'claude': 'haiku'},
        'You review the documentation. Say what is missing or no longer true, and give the exact text to add.', False),
}
# Usual orders of work. Offered when the team has those roles.
RECIPES = (
    ('Understand and plan', ('explorer', 'planner')),
    ('Find bugs and plan fixes', ('reviewer', 'planner')),
    ('Security, start to end', ('explorer', 'security', 'planner')),
)
CHOICES = [(key, role.title) for key, role in ROLES.items()]


def model_for(role, account):
    """The template's model if this account's program offers it. Otherwise the account decides."""
    name = role.models.get(account.provider, '')
    return name if name in account.program.get('models', []) else ''
