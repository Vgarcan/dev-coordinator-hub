"""Every explanation of the site, written once. The "?" buttons show it.

Each entry says what the thing is, what happens if you touch it and whether you can go back.
"""
TERMS = {
    'request': ('Request', 'What you ask an agent for, in your own words. It reads the project and answers in writing.',
                'Sending one uses some of the AI account\'s allowance. It changes nothing in your code.',
                'You can stop it at any time.'),
    'summary': ('Project summary', 'A short description written by an agent: what the project is, what it is built with, how to start it and what is unclear.',
                'The agent only proposes it. It is not saved until you accept it.',
                'Yes. You can discard it or ask for another one whenever you like.'),
    'branch': ('Branch', 'A separate line of work in Git. Changes stay in it until they are joined to the main branch.',
               'This screen only looks. It does not join, move or delete anything.',
               'Git keeps every saved change, so earlier versions are still there. It does not keep databases, passwords or files it was told to ignore.'),
    'project': ('Project', 'A folder with code that your server offers to this site.',
                'Once enabled, your agents can read a copy of its last commit. Once disabled, they no longer can.',
                'Yes, enable and disable it whenever you like. Its summary is kept.'),
    'agent': ('Agent', 'A member of your team with a role: a name, an AI account and some instructions.',
              'Creating agents costs nothing. They only use your allowance while they work.',
              'You can always edit one. If you delete it you have to create it again, but its work is kept.'),
    'team': ('Team', 'The agents of this project. Each one has a job and thinks only as much as that job needs.',
             'Light agents answer everyday questions with few tokens. Strong ones are for work where a mistake is expensive.',
             'Yes. Add, change or delete agents whenever you like. Other projects are not affected.'),
    'manager': ('Project manager', 'The person you talk to about this project. They answer what is already known, and pass everything else to a department.',
                'It uses a light model and cannot open your code, so it costs little. Questions and permissions reach you here and in the cockpit.',
                'Yes. Change or delete it like any other agent. Its work is kept.'),
    'department': ('Department', 'One person responsible for a kind of work, such as development. They do it, or hire specialists for one task each.',
                   'You do not create the specialists: they appear, leave what they found and go. A request can hire up to 3.',
                   'Yes. Change its model, its instructions or what it takes care of at any time.'),
    'hire': ('Hiring', 'A specialist does one task for a department: find something, look for bugs, check the security, plan or review the documentation. Each one uses the model its work needs.',
             'With this on, you see each plan and say yes, no or what to change. Without it, they start by themselves, always within your most tokens per request.',
             'You can stop the request at any time.'),
    'question': ('Questions', 'Something only you can decide, and that changes the work. Tap an option or answer in your own words.',
                 'The work waits until you answer. Your answer stays in the notebook, so nobody asks again.', 'You can remove it from the notebook.'),
    'notebook': ('Notebook', 'What the project remembers: your answers, the decisions taken and what each file holds.',
                 'Agents receive it, so they do not read again a file that has not changed. When a file changes, its note is thrown away. Checking it uses no tokens.',
                 'Remove any line you no longer agree with.'),
    'role': ('Best at', 'The kind of work this agent is for. When you tap a suggestion such as "Security", its agent is chosen for you.',
             'It does not change how the agent works. That is what the instructions are for.', 'Yes, at any time.'),
    'tokens': ('Tokens', 'The unit AI usage is counted in. A token is about three quarters of a word, read or written.',
               'Reused tokens are text the AI had already read moments before. They cost much less.',
               'No. Smaller requests and lighter agents use fewer.'),
    'relay': ('Agents in turns', 'Several agents work on the same request, one after another. Each one leaves a short note, and the next starts from it instead of reading everything again. The last one writes your answer.',
              'It uses the allowance of every agent in it. The maximum is checked between agents, so the one working can go over it before it ends.',
              'You can stop it at any time. The notes already written are kept.'),
    'maximum': ('Your maximum', 'How much of your plan the agents may use. Plans have two counters: one restarts every 5 hours and the other every week.',
                'When a counter reaches your maximum, new requests wait and start by themselves when it restarts. '
                'One that has already started is allowed to finish, so it can go slightly over. What you use outside this site counts too.',
                'Yes. Raise it or leave it empty at any time.'),
    'instructions': ('Instructions', 'How you want it to work: what to look at, how to talk to you and what to avoid.',
                     'They apply to the next requests. Earlier ones do not change.', 'Yes, rewrite them whenever you like.'),
    'account': ('AI account', 'Your Claude or ChatGPT account. Agents think with it and use its allowance, not extra money on top of your plan.',
                'The password never passes through here. The session is stored only on your server.',
                'Yes. Removing an account also removes its agents.'),
    'model': ('Model', 'The "brain" the account uses. The most capable ones reason better, but take longer and use more.',
              'If in doubt, leave the default. A change only affects the next requests.', 'Yes, at any time.'),
    'effort': ('Effort', 'How much the agent thinks before it answers.',
               'More effort usually gives better answers to hard questions, in exchange for time and allowance.', 'Yes, at any time.'),
    'server': ('Server', 'The computer that holds your code, where the agents work. It asks this site for work. The site never connects to it.',
               'If it is off, requests wait in the queue.', 'You can pause it or revoke it whenever you like.'),
    'pause': ('Pause', 'The server stays connected but starts nothing new.',
              'Work already in progress finishes. The rest waits.', 'Yes. Remove the pause and it carries on where it was.'),
    'revoke': ('Revoke access', 'Cuts the connection between that server and this site at once.',
               'Use it if you lose control of the computer. It deletes nothing there.',
               'To connect it again you need its terminal: dch-runner pair.'),
    'minutes': ('Minutes per request', 'The longest any request may take. When time runs out, it stops by itself.',
                'A short limit avoids using too much. A long one lets big requests finish.',
                'Yes. The server sets the maximum, and it cannot be raised from here.'),
    'code': ('Phone code', 'The six digits in your authenticator app, the same one you use to sign in.',
             'We ask for it before changes that give more access, in case someone picks up your phone while you are signed in. It lasts 10 minutes.',
             'Removing access never asks for it.'),
    'zone': ('Allowed folders', 'The folders your server lets this site see. They are chosen on the server itself.',
             'The site cannot add more, not even by mistake.', 'Change them in the server\'s terminal.'),
    'read': ('Read only', 'Agents work on a copy. They cannot change, delete or publish anything.',
             'They cannot see your passwords, files that are not in Git, or other projects either.',
             'No need: there is nothing to undo.'),
    'commit': ('Last commit', 'The last version of the project saved in Git. That is what the agent reads.',
               'It does not see changes you have not committed yet.', 'Commit them and ask again.'),
}


def rows():
    return [{'key': key, 'title': title, 'what': what, 'effect': effect, 'undo': undo}
            for key, (title, what, effect, undo) in TERMS.items()]


# What to do about each reason a job can fail: page and button. Codes come from Job.Error.
FIXES = {
    'login': ('The AI account is signed out.', 'Connect it again and repeat the request.', 'settings#accounts', 'See accounts'),
    'limit': ('The account has reached the limit of its plan.', 'Wait until it renews or use an agent with another account.', 'agents', 'See agents'),
    'timeout': ('It ran out of time.', 'Try a smaller request or allow more minutes on the server.', 'settings#servers', 'See servers'),
    'interrupted': ('The server stopped halfway.', 'None of your code was lost. You can repeat it.', '', ''),
    'not_allowed': ('The server did not allow it.', 'Check that the project is still enabled and the account connected.', 'index', 'See projects'),
    'snapshot': ('The project could not be copied.', 'Check that the repository is healthy on the server.', 'settings#servers', 'See servers'),
    'sandbox': ('The isolated copy could not be prepared.', 'Look at the server\'s checks.', 'settings#servers', 'See servers'),
    'output': ('The answer arrived badly formed.', 'Repeating the request usually fixes it.', '', ''),
    'model': ('The account does not accept that model.', 'Choose another one in the agent or in the account.', 'agents', 'See agents'),
    'agent': ('The AI program reported an error.', 'Repeat the request. If it happens again, read the message below.', '', ''),
}

# Starting points for people who do not want to write from scratch: the role that suits it, its button and its words.
IDEAS = {
    'explain': ('explorer', 'Explain it', 'Explain this project as if it were my first day: what it does, how it is organised and where to start reading.'),
    'bugs': ('reviewer', 'Find bugs', 'Find likely bugs in the code. For each one give the file, why it can fail and how you would check it. Sort them by severity.'),
    'security': ('security', 'Security', 'Review the security: exposed keys, permissions, unvalidated input and risky dependencies. Say what you would fix first and why.'),
    'next': ('planner', 'What next?', 'Suggest the three most useful next steps for this project, from least to most work. Keep them small and easy to check.'),
    'docs': ('writer', 'Documentation', 'Say which important parts are not explained in the documentation and what each one should say.'),
}
