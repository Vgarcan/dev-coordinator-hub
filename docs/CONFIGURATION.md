# Install and configure on any system

There are two parts. Office is the private site and is installed once. The runner starts the
agents and is installed for each Linux user who owns projects. The runner connects to Office over
HTTPS. Office never connects to the runner.

| What you want to change | Where |
| --- | --- |
| Address, name, keys, time zone and data of the site | `backend/.env` |
| Allowed folders, time limit and sandbox of a server | `~/.config/dch-runner/config.toml` |
| Servers, enabled projects, accounts, models, language and pause | Settings, in Office |
| Agents: account, model, effort and instructions | Agents, in Office |

None of those files goes into Git. The allowed folders are defined only on the server. Office
chooses among them and cannot add more. It does not send commands or paths either.

A "server" in Office is one user of one computer, not the whole computer. The runner works with that
user's permissions, never as root. Another user of the same computer is another server, with its own
folders and accounts.

## Office

1. Copy `backend/.env.example` to `backend/.env` with permissions 600.
2. Fill in the required part. `DCH_PUBLIC_URL` also supplies the allowed hosts, CSRF and
   Turnstile. [ACCESS.md](../backend/ACCESS.md) explains how to generate the keys and register
   the administrator.
3. Run `python manage.py migrate` and `python manage.py collectstatic --noinput`.
4. Run `python manage.py check`. It reports anything missing.
5. Start the application server. Listen on `127.0.0.1` if the proxy is on the same machine.

The earlier variables (`DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` and
`TURNSTILE_HOSTNAMES`) still work and take priority.

Attempt limits and used TOTP codes are stored in the database, so several web processes share
them. `migrate` creates the table: run it before restarting.

### Database

With `POSTGRES_DB` in `.env`, Office uses PostgreSQL, together with `POSTGRES_USER`,
`POSTGRES_PASSWORD`, `POSTGRES_HOST` and `POSTGRES_PORT`. The user needs permission to create
tables in its schema and nothing else. Back it up with `pg_dump`. Without that variable it uses
SQLite, which is enough for one person and a couple of runners.

To move from SQLite to PostgreSQL, export before adding the variables and load afterwards:

```bash
umask 077
python manage.py dumpdata --natural-foreign --exclude contenttypes --exclude auth.permission \
  --exclude sessions --output data.json
# add POSTGRES_* to backend/.env
python manage.py migrate
python manage.py loaddata data.json
rm data.json
```

The file contains password hashes and encrypted secrets. Delete it when you finish. Sessions are
not copied, so you have to sign in again.

On SQLite, copy the database with `sqlite3 db.sqlite3 ".backup copy.sqlite3"`. Copying only the
file may miss the latest changes, which are in `db.sqlite3-wal`.

### Daily copy

```bash
python manage.py backup --daily
```

It copies the database now and every day at 04:30, checks that each copy can be read and keeps the newest
14 in `~/office-backups` (`DCH_BACKUP_DIR`). Settings shows when the last one was made, and the Dashboard says
so if it is more than two days old. The copies hold password hashes and encrypted secrets, so only their
user can read them. They are on the same computer: copy the folder somewhere else too, and keep `backend/.env`
apart, because the keys in it are needed to sign in after restoring.

To restore, stop the site and load the copy into an empty database:

```bash
pg_restore --no-owner --dbname NEW_DATABASE office-YYYYMMDD-HHMMSS.dump   # PostgreSQL
cp office-YYYYMMDD-HHMMSS.sqlite3 db.sqlite3                              # SQLite
```

Point `backend/.env` to it, run `python manage.py migrate` and start the site.

### Red numbers and the chosen project

A red number says how many things wait for you behind a button. Follow it: the button, the tab with a number and the row
with a red edge. It goes out when you answer, decide, read or fix it.

| Place | What it counts |
| --- | --- |
| Work items | Requests to review or decide, and the last failure of a project, until you open it |
| Projects | Everything that waits in each project. Its tabs say where |
| Questions, Threads | Questions without an answer, and conversations with an answer you have not opened or that wait for your decision. On a phone both are behind the menu button, which counts each one once |
| Settings | Servers without connection or to be updated, accounts to connect and limits that hold work back |

The same thing can be in two places, such as a request in Work items and in its project. Solving it puts out both. The
Dashboard lists them all once.

The project chosen in the Dashboard, or above any list, stays chosen in that browser. Buttons, numbers and lists show
only that project until you choose another or **See all**, whose number is what waits in the rest. Servers and accounts
belong to every project, so they are always counted.

### Notifications

In Settings, **Turn on in this browser** makes that phone or computer receive a notice when a project needs
an answer or a permission, finishes or fails, also with the site closed. On an iPhone or iPad the site has to
be added to the Home Screen and opened from there first; Apple only allows it that way.

A notice travels through the browser maker's own service (Google, Mozilla, Apple or Microsoft). Office
encrypts it for that browser, and it only says the project and what it needs. The signing key comes from
`DJANGO_SECRET_KEY`: if you change that key, turn notifications on again in each device. Those services ask
for a contact; set yours with `DCH_PUSH_CONTACT` if you want them to reach you.

Each project has its own sound, played by the page while it is open. With it closed, the device uses its own.

## Runner

It needs Linux with systemd, Python 3.11 or later, git and
[bubblewrap](https://github.com/containers/bubblewrap). Install it as the user who owns the
projects, never as root.

1. In Office, open **Settings**, type the code from your phone and press **Add server**.
2. On the server, inside a copy of this repository:

   ```bash
   runner/install.sh --office https://office.example.com --name home
   ```

3. Type in Office the code shown in the terminal. The token is never shown or copied.
4. Answer the questions in the terminal: which projects Office may see, in which folder it may start
   new ones, and whether you want to connect a Claude account.

The installer leaves the runner working as a service of that user, so it starts with the server. It
needs no administrator. To update the runner, update the copy of the repository and repeat
`runner/install.sh`: it keeps the configuration.

Everything else is done in Office. These commands remain for specific cases:

| Command | When |
| --- | --- |
| `dch-runner allow FOLDER` | Add an allowed folder |
| `dch-runner projects FOLDER` | Choose the folder where Office may start projects. `--existing FOLDER` also lets it link the ones that folder already has |
| `dch-runner login ACCOUNT` | Sign in to Claude |
| `dch-runner pair` | Connect a revoked server again |
| `dch-runner doctor` | Check everything from the terminal |
| `dch-runner update` | Update the Claude and Codex programs the agents use. See [Updates](#updates-of-claude-and-codex) |
| `dch-runner back PROGRAM` | Use again the copy of `claude` or `codex` from before its last update |
| `dch-runner scan` | List the user's repositories |
| `dch-runner service` | Create the service again |

Without systemd, use `dch-runner run` with the process manager you prefer.

Away from home, connect over SSH through a private network such as Tailscale. Do not publish the SSH
port or add a terminal to Office.

### Updates of Claude and Codex

The agents can have their own copy of each program, apart from the one in your terminal. Until the first
`dch-runner update` they share it, so an update in the terminal reaches them without any check.

```bash
dch-runner update --look              # only says whether there is a newer one
dch-runner update                     # both programs
dch-runner update claude              # one of them
dch-runner update claude --release 2.1.358
dch-runner back claude                # the copy from before
```

- **Only this terminal installs.** Office says when there is a newer one, in the Dashboard and in Settings, under
  Servers. It has no button and no address to install anything, and no model takes part.
- The server asks each provider once a day which version is the newest. For Claude it is the stable channel. A model
  that has just come out may need a later one: bring it with `--release`.
- Programs come from `downloads.claude.ai` and `releases.openai.com`, the addresses their own installers use, and must
  have the SHA-256 that the provider publishes there. This detects a broken download, not a provider that has been
  attacked.
- Codex comes in two pieces, `codex` and `codex-code-mode-host`. Its newer models run every command through the second
  one. If it is missing, Settings says so, and `dch-runner update codex` brings it, also without a newer version.
- Before any agent uses it, the new one is tried in the sandbox: it starts, has every piece, still has the options Office needs, lists
  its models, and each account is still signed in and says how much is used. None of this calls a model. If something
  fails, the agents keep the one they had. It cannot tell whether the answers are as good as before.
- An agent at work ends with the program it began with.
- The copy from before is kept, about 300 MB each. **Go back** in Settings uses it again and asks for the phone code.
  Office may only name the copy the server already has. Going back may ask you to sign in again, if the newer program
  changed how it keeps the session.
- Copies live in `programs`, inside `state_dir`. Delete that folder to share the program of the terminal again.

### Provider programs

The runner uses each provider's official program, installed for the same user. Settings shows which
ones it finds and their versions.

- **Claude:** follow the [Claude Code guide](https://code.claude.com/docs/en/setup).
- **Codex:** use the program OpenAI publishes as a single file. The npm package does not work,
  because it needs Node inside the sandbox. On an x86-64 computer:

  ```bash
  curl -fsSL https://github.com/openai/codex/releases/latest/download/codex-x86_64-unknown-linux-musl.tar.gz \
    | tar -xzO > ~/.local/bin/codex && chmod +x ~/.local/bin/codex
  ```

### Options in config.toml

| Option | Default | Use |
| --- | --- | --- |
| `name` | required | Name it connects with. Office can change the one it shows, in Settings, under Servers |
| `language` | `"English"` | Language of the answers unless Settings says otherwise |
| `state_dir` | `~/.local/state/dch-runner` | Temporary copies and lock |
| `[office] url` | required | HTTPS address of Office |
| `[office] token_file` | `"token"` | File with the token, permissions 600 |
| `[office] poll_seconds` | `5` | How often it asks for work |
| `[office] web_accounts` | `true` | `false` rejects accounts created in Office |
| `[limits] timeout_minutes` | `15` | Time limit of a request. Settings can lower it, not raise it |
| `[programs] claude`, `[programs] codex` | name of the provider | Path of the official program |
| `[sandbox] bwrap` | `"bwrap"` | bubblewrap program |
| `[sandbox] read_only` | `[]` | Extra paths the agent may read |
| `[sandbox] browser` | looks for one | Chromium or Chrome for the pictures that agents take. `"none"` turns them off |
| `[[accounts]] name` | required | Local name of the account |
| `[[accounts]] provider` | required | `"claude"` or `"codex"` |
| `[[accounts]] home` | `~/.config/PROVIDER-profiles/NAME` | Session of that account |
| `[[accounts]] program` | the one in `[programs]` | Path of the official program |
| `[[accounts]] model` | `""` | Empty uses the account's own |
| `[[folders]] path` | required | An allowed folder |
| `[[folders]] name` | name of the folder | How it appears in Office |
| `[[folders]] depth` | `2` | Levels searched for repositories |

| `[projects] folder` | none | Name of the allowed folder where Office may start projects |
| `[projects] existing` | `[]` | Folders whose repositories Office may link. Two levels are searched |
| `[projects] keys` | `true` | Whether this server keeps the [real keys](#keys-and-variables) of its projects |
| `[github] key_file` | `"github-key"` | File with the limited key of [GitHub](#github), permissions 600 |
| `[github] public` | `false` | Whether Office may [send](#github) to repositories that anybody can read |
| `[github] url`, `[github] api` | those of github.com | For a GitHub of your company, such as `https://git.example.com` and `https://git.example.com/api/v3` |

Paths accept `~`, environment variables and paths relative to the file. A misspelled name is an
error. Changes apply by themselves within a minute. If the file becomes invalid, the last valid
version stays active. Use `--config` or `DCH_RUNNER_CONFIG` for another location.

### Projects folder

One command on the server, once, lets you add projects from Office afterwards:

```bash
dch-runner projects ~/projects                  # new projects
dch-runner projects ~/projects --existing ~     # and links to the ones you already have
```

**New project**, in Projects, then offers three ways. All need the code from your phone, and the project
starts enabled.

- **From scratch:** the server makes a folder with Git, a README that holds your words and a first commit.
- **Already on the server:** you choose one from the list the server offers. It makes a link in the projects
  folder and leaves the project where it is. Agents read a copy of its last commit, so files that Git ignores
  never reach them.
- **From GitHub:** you choose one of the repositories of your [key](#github). The server copies it, with its history.

Office sends a name, never a path. The server refuses names that already exist, and links to private folders
such as the ones that hold your sessions. A repository copied into the projects folder by hand also appears,
disabled, within a minute.

### GitHub

Office can bring your repositories and send there the changes you accept. It needs a key of its own, which you make once on
GitHub. Settings, under Servers, has the link to that page with almost everything filled in. It needs runner 0.18.0.

1. Open the link. Under **Repository access** choose **Only select repositories** and mark the ones you want here. The only
   permission is **Contents**, with read and write.
2. Press **Generate token** and copy the key.
3. In the terminal of the server, run `dch-runner github` and paste it. It says which repositories it shows. If some are
   public, it asks whether Office may send to them.

- **The key stays on the server**, in a file that only your user can read. It is never typed in Office, and agents cannot see it.
- Only the limited kind is taken, the one that starts with `github_pat_`. GitHub itself keeps it to the repositories you marked.
  The session of your terminal (`gh`, or a saved password) is never used.
- To add or remove repositories, change the key on the page of GitHub. Office shows it within ten minutes.
- It lasts a year at most. Settings tells you two weeks before it ends. To stop using it, run `dch-runner github --forget` and
  delete it on GitHub.

**To send**, open the History of a project that lives in the [projects folder](#projects-folder) and press
**See what would go out**. No model takes part.

1. The server asks GitHub what it has, looks for passwords and keys in everything that would go out, and shows you the changes,
   the files and their lines. Nothing leaves yet. Office forgets those lines when you decide, or after one day.
2. You confirm with the phone code. The server sends exactly that, or nothing if something moved since you looked.

- **It only adds.** It never forces, deletes or sends tags or other branches. If GitHub has changes that are not on the server,
  it stops and says so: bring them in the folder of the project, with Git.
- **Only to private repositories**, until you run `dch-runner github --public yes`. What was public may have been read before you
  take it back, so somebody who entered Office must not be able to open that door.
- **Passwords and keys** are looked for in every version of every file that would go out, in the names of files and branches and
  in the words of each change, because what was written and then removed stays in the history. Files that are only in that
  history are named on the page. Packed files are pointed out and not opened. Something with the exact form of a real key stops it. Something that only looks like one is
  shown with its file and line, never with its value, and you say whether it is real. This finds the usual ones, not all of them.
- **A project that is not on GitHub yet**: make an empty repository there, add it to the key and choose it the first time.
- It warns you when the repository is public, and when GitHub may run automations (`.github/workflows/`) after it arrives. The
  key may not change those files: a change in them has to be sent from the terminal.
- It does not send submodules, Git LFS or projects without their whole history.

### Accounts and agents

Add accounts in Settings. You can have several from the same provider. The ones written in
`[[accounts]]` also count and take priority.

- **Codex** connects from Settings. Office shows the OpenAI address and a single-use code that
  expires after 15 minutes. You may first have to turn on device code sign-in in the security
  settings of ChatGPT.
- **Claude** connects in the server's terminal with `dch-runner login ACCOUNT`. Anthropic
  [does not allow](https://code.claude.com/docs/en/legal-and-compliance) other applications to
  relay that sign-in.

The official program stores the sessions on the server. Office never receives them.

Each account in Settings lists the agents that use it. **Move agents to another account** gives them
all, or those of one project, to another account of the same server. Between Claude and ChatGPT each
agent takes the newest model of the same level: Haiku and Luna, Sonnet and Sol, Opus and Astra. An
agent with another model takes the account's own. Work already sent stays where it was.

One project can mix accounts, for example a project manager on Claude and Development on ChatGPT.
The specialists a department hires use the account of its head.

An agent is a name, an account, a model, an effort level and some instructions. It belongs to one
project or helps on all of them. It reads, unless you [let it work](#agents-that-work). Each request keeps the values it was sent with. The runner never switches to another
account when one reaches its limit. Check with your organisation before using a work account (D-008).

Each project page has its team. **Add from a template** creates agents whose model and effort match
their work, from a light Explorer to a strong Security reviewer. The templates are in
`backend/runners/roles.py`. A template's model is only used when the account's program lists it.
Tapping a suggestion such as "Security" picks the agent made for it.

### Photos

Open an agent and choose a picture under **Photo**: JPEG, PNG or WebP, up to 15 MB. You see it wherever that
agent works or writes to you, and in its notices. Office cuts a square of 192 pixels, keeps only that and
forgets the original, with its place and date. An agent without a photo shows its initial.

### Logos of the accounts

Each agent shows the account it uses, with a plain mark: **C** for Claude and **G** for ChatGPT. To tell several accounts
apart, give each one a logo in Settings, Accounts, **Logo**: JPEG, PNG or WebP, kept whole on white. This repository does
not include the logos of the providers, because both ask for permission to use them. What you choose stays in your
database.

### Usage and limits

Settings and the Dashboard show how much of each plan is used, in its 5-hour and weekly counters. The
runner asks the official program every 10 minutes and around each request. This calls no model.

In Settings, under Accounts, each counter has a maximum. A new account starts with 80% in
both (D-009), and you can change it:

- At the maximum, requests wait and start by themselves when the counter restarts. Other accounts
  carry on.
- The runner checks again right before it starts. If the program does not answer, the request waits.
- While an agent works, the runner looks again every five minutes and stops it if the account has reached the maximum. What
  it changed until then is kept. Usage can go slightly over in those minutes.
- Usage outside Office counts too, because the counters belong to the whole account.

Codex accounts report their counters from runner 0.8.0. The runner asks the program's own local server
(`codex app-server`, still marked experimental) with `account/rateLimits/read`. This has been checked
with the official program without a session and with a stand-in, not yet with a real account. A plan
that does not report its counters makes requests wait while it has a maximum: remove the maximum if
you want to use it.

#### Spending

**Spending** shows where the work went by day, account, project, agent and model. Office works it out from what each
step reported, so opening it uses no tokens. **Compare** puts the models side by side.

- Amounts are in **Office dollars (D$)**: one million is one real dollar at the provider's public price. You are
  not billed for them. They make work of different models and providers comparable.
- Claude's program says what each step would cost, and that figure is kept. For ChatGPT, and when the program does
  not say, Office uses the table in `backend/runners/prices.py`. Update it when a price changes or a new model
  appears. A model that is not there is counted apart and never as free.
- Each step keeps the price of its day, so a later change does not rewrite the past.
- **Was it useful?** under an answer is only for you. With it, Spending shows what each useful answer cost,
  counting the ones that were not.

**Weekly budget**: each project can have one, in Office dollars. Set it in **This week**, on the project's page. The page
shows what the project spent in its last four weeks, to help you choose. Amounts can be written as `500k` or `1.5M`.

- A week goes from Monday to Sunday, in the time zone of the site (`DCH_TIME_ZONE`).
- When it is used up, new work of that project waits and the Dashboard says so. Other projects carry on. It goes on by
  itself on Monday, or as soon as you add to it.
- What you add under **Extra this week** is gone on Monday. The weekly amount stays as it was.
- Office checks it before each step starts, so a request shared by several agents stops between two of them. A step that
  has already started is allowed to finish, so a week can go slightly over.
- A step without a known price is not in the amount. The page says how many there are.
- The maximum of each account stays above it: a project with budget left still waits when its account is at its maximum.
- It starts empty, and a project without a budget is not limited by it.

**Subscriptions**, the third tab, is about each account, whatever the project:

- The tokens taken out in the period and their worth at public prices, in real dollars.
- What you pay a month, if you write it in Settings, under Accounts. It is only used to compare.
- What 1% of each counter buys. Office compares how far the counters moved during each step with what the step cost.
  From there comes how much the whole plan could give in a month.
- The same figure week by week, and whether the last four weeks gave more or less than the four before.

These figures need a runner from 0.10.0 on and at least 10 points of a counter, so they start empty. The counters are
rounded, and the margin is always written next to the figure. Using the same account outside Office while an agent
works makes the plan look smaller than it is, and a different mix of models can move the figure a little.

Each request shows the tokens it read, reused and wrote, as the program reports them. A request that
was stopped halfway may have no figures.

Questions carry the summary you accepted for the project, up to 4,000 characters, so the agent does
not start from nothing. Projects with more than 300 files send a list of folders instead of files.

### Project manager and departments

**Set it up**, on a project page, adds two people to that project: a project manager on a light model
and Development on a medium one. After that you write to the manager, under "What do you need?".

- The manager does not read the code. It answers what the project already knows, asks you, or passes
  the request to a department.
- The head of the department answers, asks you, or hires specialists: an Explorer, a Planner, a
  Reviewer and so on. Each one does a single task and leaves a note. Nothing has to be created.
- Departments hire without asking, inside the limits below. "Ask me before hiring", in the team of the project, makes
  each plan wait for you: approve it, ask for something different or end it there.
- Each message of yours can lead to three specialists and three questions at most.
- **Most tokens per request** works as in [agents in turns](#agents-in-turns): it is checked between
  one step and the next, so the one at work can go over it.
- You can write at any time. See [threads](#threads).

To add a department, create an agent with the position "Department" and say what it takes
care of. The manager chooses by that sentence. The first ones are in `backend/runners/roles.py`.

It needs runner 0.5.0 or later. Agents you call yourself, and turns, work as before.

### Notebook

Each project remembers three things, so that nobody pays to find them out again:

- your answers and the decisions a department took, which you can remove one by one;
- a line about each file an agent read, up to 300 files;
- the latest requests and how they ended, which only the manager receives.

The runner compares the version Git keeps of each file with the one that was read. If it changed, the
line is dropped and the file is read again. This uses no model. A project summary does not use the
notebook: it is always written from the code. Agents can still open any file they need.

### History

Each project shows its branches and latest changes: what is still open, what another branch already
includes, what the main branch has and what is not on GitHub yet. **See branches** opens the timeline.

- The runner reads this with Git once a minute and sends it when something changed. It uses no model.
- It only sends projects enabled in Settings, up to 40 branches and 80 changes: names, descriptions
  and dates. E-mail addresses, file names and the address of the repository stay on the host.
- Looking does not connect to GitHub, so what is there is as the server last saw it.
- Looking at this screen changes nothing. It needs runner 0.6.0 or later.

### Go back

In a project that lives in the [projects folder](#projects-folder), press a change in its history to undo only that one or
to return to that point. No model takes part. It needs runner 0.14.0 and Git 2.40 or later.

1. The server works out which files would change, without touching the folder, and Office shows them with their lines.
   Those names and lines do reach Office. It forgets them when you decide, or after one day.
2. You confirm with the phone code. Nothing happens if the project has a new change since you looked, or if other files of
   the list now have unsaved work.
3. The server adds **one more change** to the branch in use. Nothing leaves the history, so you can undo that one too.

- **Work that is not in Git** is copied first to a branch called `saved/` and the date. Files that the change does not touch
  stay as they are. If it does touch one, the page warns you: the folder takes the new text and yours stays in that branch.
  To see it: `git show saved/DATE:FILE`. To bring it back: `git restore --source saved/DATE FILE`.
- **A file that Git ignores**, such as `.env`, is never written over. If one is in the way, nothing is done.
- It stops and says why when later changes touch the same lines, when a merge or a rebase is half done, when the folder is
  not on a branch, and with submodules or Git LFS.
- It runs no hooks and no tests, sends nothing to GitHub and does not touch databases. If the project is running from that
  folder, restart it yourself.
- An answer that takes more than 10 minutes closes the request, so an old decision never runs later.
- **Only the server decides where this is possible**: projects that are whole repositories inside the projects folder. Linked
  ones and those in other allowed folders stay read only. Keep Office's own folder out of the projects folder.

### Goals

Each project holds what you want from it. A goal has a title, a reason and up to 12 criteria that say
when it is done. **Goals**, in the Dashboard, shows them all with what is happening right now.

- Mark a criterion when you have checked it. A goal can only be closed when all of them are met.
- In "What do you need?" you can say which goal a request is for. The agents then receive that goal
  and its criteria. Only the manager receives a line about each of the others.
- Agents cannot change goals or mark criteria.
- Removing a goal keeps its work and what was decided.
- **Questions** gathers what waits for you in every project. **Decisions** lists what every agent has
  to respect. You can write one yourself or remove it.

It needs runner 0.7.0 or later. With an earlier one, goals work but agents do not receive them.

### Threads

Every request is a conversation. Its page, and **Threads** in the menu, show what you said and what each agent did, with
what it took and what it cost.

- Write at the end at any time, also when the work has finished, failed or been stopped. The team goes on from there.
- The project manager reads your message, or the agent whose change waits for you, unless you name somebody with an @, such as `@Development look at the cart`, or
  choose them in the list beside the box. Only that agent works, and passes it on if it needs to.
- **Nobody, just a note** keeps what you say for the next agent and spends nothing.
- While somebody works, what you write is read in the next step.
- Each message of yours has the whole "Most tokens per request" of the project again. What the thread cost is in Details.
- Agents receive your first message, the latest ones (about 6,000 characters at most) and the notes of the work in
  progress. What was decided and what is known of the files comes from the notebook.
- A project can have several requests waiting. They are done one at a time, in order.

**Pictures**: up to 4 in each message, in JPEG, PNG or WebP. Choose them, or paste a screenshot in the box. Office makes its
own copy, 1568 pixels at most on its longest side and without the other data of the file, and keeps it in its database, so
it is also in the daily copy. Only people who can enter Office see them. The 6 newest ones of a thread are within reach of
the agents. Claude opens the ones it needs. Codex receives the ones of your last message. The project manager cannot see
them: it passes the request to a department.

To go on with a thread that has ended, or to send pictures, the server needs runner 0.16.0 or later.

### Agents that work

An agent reads a copy of the project and answers. One of a project can also **work**: open it from the Team tab, and press
**Let it work** under "What it may do". It asks for the phone code. Taking the permission away never does, and counts from
the next step. The project manager never works, and neither does an agent that helps on every project.

1. It changes its own copy of the last commit, runs commands there and corrects what fails.
2. The server keeps the result in a branch of its own, `agents/` and the number of the thread, and runs the **test command**
   of the project on a clean copy. Write it in the Team tab, under Limits, in one line: `python manage.py test`.
3. If the tests fail and they passed before, the same agent corrects its work, up to twice after each message of yours and
   always within the maximum of tokens.
4. The thread shows the files with their lines, and how the tests ended. **Accept** adds the change to the branch in use, as
   one change that can be [undone](#go-back). **Discard** leaves the project as it was. To ask for something different, write
   in the thread: the agent goes on from its own branch.

- Nothing reaches the project without you, and accepting sends nothing to [GitHub](#github).
- If an agent fails or reaches a limit, what it did is kept, and **Try again** goes on from there.
- If the project changed meanwhile, both are joined when they do not touch the same lines. If they do, nothing is done and
  the next message starts from the project as it is now. It is also refused when a file it needs has unsaved work.
- The page marks the files that programs on your computer may use by themselves, such as `.claude/`, `.vscode/` or
  `.github/workflows/`. Read those before you accept.
- When a change can be seen, the agent shows it with up to four pictures, next to its answer. It starts the project in its
  closed sandbox and opens the page there, as a phone or as a computer. It needs Chromium, Chrome or the browser that
  Playwright leaves in your computer: nothing is installed. Styles that a page takes from other sites are missing, because
  there is no internet. Only Claude agents can do it for now: Codex closes its commands in too tightly to open a page.
- When a difference is too long for the page, it says so, gives the command to read it on your server and asks again before
  accepting. Every file is always named.
- Left out: links, files that Git ignores, files over 5 MB, and changes of more than 300 files or 20 MB.
- There is no internet, so an agent cannot install packages. What is already installed in the folder of the project
  (`.venv`, `venv` or `node_modules`) is there, read only. Tests have 10 minutes, and no database server.
- Discarded branches stay in Git. Remove one with `git branch -D agents/NUMBER`.

It needs runner 0.17.0 and Git 2.40 or later, and a project in the [projects folder](#projects-folder). A change
that touches `.gitattributes` needs Git 2.41.

### Keys and variables

Some projects read settings from their environment, such as the key of a payment service. **Keys and variables**, in the Team
tab of a project of the [projects folder](#projects-folder), is the place for them. Every change there asks for the phone code.
It needs runner 0.20.0.

Each one can have two values:

- **A test value.** Agents and the automatic tests find it in the environment. Agents read it, so it reaches their provider:
  invent it. Office refuses one that has the form of a real key.
- **A real key.** Your browser closes and signs it before it leaves, and only your server can open it. Office carries it closed and
  forgets it when the server has it. It is kept in the private folder of the runner, in a file that only your user can read. Agents only
  know its name. Nobody can read it back from Office, so keep your own copy.

To keep real keys, make the **keys password** once, in the terminal of the server, which needs `openssl`:

```bash
dch-runner keys
```

It shows the password once. Save it in the password manager of your phone. Office asks for it when you keep a real key or use them,
and it never leaves your browser. The server keeps and uses no real key without that signature, so writing in the database of Office
is not enough. Run the command again for a new one: the old one stops working, and the keys stay.

With each real key you write up to five addresses, such as `api.example.com` or `api.example.com:8443`. They are closed with the
key, so changing them means typing it again.

**Check with the real keys** runs one command of yours on the project as it is, or on a change that waits for you. It is the only
moment when the real keys are used.

1. Write the command once, such as `python manage.py check_payments`. It should end with an error when something is wrong.
2. Read the change. Its code is going to receive the keys, and an agent wrote it.
3. Type the keys password and press **Check it**. Before it goes, you see all that you
   sign: the command, the exact commit and the test values. It runs on a clean copy, in a closed zone, for five minutes at most and without any model.

- It can only connect to the addresses of the keys, with HTTPS. Each of them could receive any of the keys of the project. The page says where else it tried to go. Programs reach them
  through the variable `HTTPS_PROXY`, which `curl`, Python and Node 24 or later follow. Databases and other kinds of connection
  do not work in a check.
- You see the last lines of what it said, with the keys covered. Agents never receive them. They are deleted after a week, and the
  copies of the database leave them out.
- Use the keys of the test mode of each service whenever it has one. What a check does in a service cannot be undone from here.
- To keep no keys on a server, write `keys = false` under `[projects]` in its `config.toml`.

### Agents in turns

"Use several agents in turns", in the request form, sends one request to two, three or four agents.
You choose who takes part, in what order, and the most tokens they may use together.

- Every agent but the last leaves a note: what it found, the files that matter and what is missing.
  The next one receives the notes, not the conversation. The last one writes the answer.
- Office stops before the next agent when the maximum is reached, when an agent did not report its
  tokens, or after every note if you ask to read them. You then continue or end it.
- An agent is also stopped halfway when it has used what was left, or a quarter of the maximum if less than that was left.
  What a Claude agent writes is estimated from its length until it ends, so the figure is approximate. Codex only says what
  it used at the end, so its agents are stopped by the maximum of their account.
- If an agent fails or you stop it, the finished notes are kept and you can try that step again.
- Changing an agent does not change a request that has already been sent.
- When they finish you can go on with the thread. From then on each message wakes only one agent.

It needs runner 0.4.0 or later. Update the site first and then the runner.

### Sensitive changes

Adding servers or accounts, signing in, enabling projects, sending one to GitHub and its keys ask for the phone code again, which
lasts 10 minutes. Removing access does not. Changes are recorded in Settings, under Changes.

### What the agent sees

It works in a sandbox with a copy of the last commit, which is read only unless the agent is allowed to work. Files ignored by Git such as `.env`,
uncommitted changes, the home folder, SSH keys, other projects, other accounts and Docker stay
outside. With Claude, an agent that reads has no commands, only tools to read files. Codex reads through commands,
which run without network, without writing and without seeing the account's session.

An agent that works runs commands with both. They run in a second sandbox inside the first one: no network, no session
of the account, no variables of the program, and nothing to write but the copy and a temporary folder. The tests run in
another one that never had them. The runner proves it in every check and says so in Settings if it fails.

It can read whatever is in Git, including a key committed by mistake. With Claude, also the session
of its own account. Only the provider's program uses the server's network, to reach its model.

### Move or retire a runner

To move it, install the runner at the destination with another name and sign in to each account
again. To retire it, press **Revoke access** in Settings and run
`systemctl --user disable --now dch-runner` on the server.
