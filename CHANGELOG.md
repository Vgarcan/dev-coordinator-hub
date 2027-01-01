# Changelog

Every version that has been in use, newest first. Office and its runner share one number. Until 1.0.0, which will
be the [MVP](docs/ROADMAP.md), the second number grows with new features and the third with corrections.
Each version has a Git tag, such as `v0.9.0`, so it can be looked at or put back.

## Not released yet

- An agent's picture of its page also works where the server has the full Chrome or Chromium, and not only the small one that
  Playwright leaves.
- Going back twice in the same second keeps both saved branches. The second one failed before.
- The public demo works from `docs/demo.html` once it is on the main branch, and the automatic checks run side by side.

## 0.20.0 · 2027-01-01

- Keys and variables of a project, in its **Team** tab. Each one can have a test value, which agents and the automatic tests find
  in the environment, and a real key, which they never see.
- A real key is closed in your browser and only your server can open it. Office, its copies and GitHub never have it. With it you
  write the addresses it may go to.
- `dch-runner keys` makes the keys password, once, in the terminal of the server. Your browser signs with it each real key and each
  check, and Office never receives it. The server keeps and uses no real key without that signature.
- **Check with the real keys** runs a command of yours on the project or on a change that waits for you, when you ask for it. It
  can only connect to those addresses, tells you where else it tried to go and covers the keys in what it shows. Only you see it.
- Agents know which variables have a real key, so they write code that works without it in the tests.
- No program in a closed zone can leave notes in the system for another one.
- Copies of a SQLite database leave out what was read of the projects, as those of PostgreSQL did.

Update the site first and then the runner. Real keys need `openssl` on the server. Database change: `0028`, the variables and the checks.

## 0.19.0 · 2027-01-01

- See the files of a project. Its new **Files** tab has the folders, a search by name and what is inside each file: code with
  its line numbers, Markdown as a page with links that open here, and pictures. **Ask about it** starts a request about that file.
- They are the files of the last change saved in Git, which is what agents read. What Git ignores, such as `.env`, is never there.
  Your server covers what looks like a password or a key, and files that usually hold them stay on it.
- It only looks: nothing changes and no tokens are used. What you open is forgotten a day later and is not in the daily copies.
- Stopping an agent no longer leaves an error in the log of the runner.

Update the site first and then the runner. Until the runner has this version, the tab says so. Database change: `0027`, what is
being read.

## 0.18.1 · 2027-01-01

- Projects that Office starts or brings can only be opened by your user. Before, other users of the same computer could read them.
  Folders made with 0.18.0 or earlier stay as they were: close one with `chmod 700 FOLDER`.

## 0.18.0 · 2027-01-01

- Bring your projects of GitHub. **New project** has a third way: choose one of your repositories and the server copies it, with
  its history, into the projects folder.
- Send to GitHub what is only on your server. The History of a project says how many changes are missing there. Press **See what
  would go out** to read them, and confirm with the phone code. It only adds: it never forces, deletes or sends anything else.
- Before you decide, the server looks for passwords and keys in everything that would go out, also in names and in what was
  removed later. A real key stops it. What only looks like one is shown with its file and line, never with its value. Files that
  were added and then removed are named too, because the history takes them along.
- It sends only to private repositories, unless you allow public ones in the terminal of the server.
- Office uses a key of its own, which you make on GitHub for the repositories you choose. It stays on the server. The session of
  your terminal is never used. Settings, under Servers, says how to make it, and tells you before it ends.

Update the site first and then the runner. Until you run `dch-runner github` in the terminal of the server, nothing talks to
GitHub. Database change: `0026`, the repositories each server shows and what is waiting to be sent.

## 0.17.1 · 2027-01-01

- Agents on ChatGPT work with its newer models. Those run every command through a second official program,
  `codex-code-mode-host`, and the copy of the agents did not have it, so they could not even read the project.
  `dch-runner update` brings it now, checked like the other one, also when the version in use is already the newest.
- When it is missing, Settings and `dch-runner doctor` say so, and the request fails with what to do instead of giving an
  answer from an agent that read nothing.

- **Security.** An agent on ChatGPT was also given the apps connected to that ChatGPT account, which are outside the
  sandbox. They are off now, for every agent. If one uses a tool that is not for its copy of the project, it is stopped.
  Claude agents never had the connections of their account, and are stopped in the same way if they ever do.

Update the runner and then run `dch-runner update codex` in the terminal of the server.

## 0.17.0 · 2027-01-01

- Agents can make changes. Give one the permission in its page, with the phone code. It works on a copy of the project, runs
  commands there without internet, and its change waits in a branch of its own.
- The thread shows the files that would change, line by line, and how the tests ended. **Accept** it with one tap,
  **Discard** it, or write what should be different. Nothing reaches the project without you, and nothing goes to GitHub.
- Write the test command of a project in its Team tab. The server runs it on a clean copy, and the agent corrects its own
  work up to twice when the tests fail because of it, always within the maximum of tokens.
- Agents show what they changed: when it can be seen on a screen, they open the page inside their sandbox and put up to four
  pictures next to their answer.
- What an agent did before failing or reaching a limit is kept, and it goes on from there.
- The Dashboard, the red numbers and the notices tell you that a change is ready.
- What you write about a change that waits for you goes straight to the agent that made it, without passing through the
  project manager. In the first real test that step had cost a third of the correction.
- Maximums also stop an agent while it works, not only before the next one: at the tokens you allow for a request, and when
  its account reaches the maximum you set.
- Agents receive first the notes about files that have to do with the request, in less space.
- After an independent security review of this version: commands have their own temporary folder, copies no longer obey the
  `.gitattributes` of a project, a change is always one commit, and the page says what it cannot show whole, which files can
  be run and which names have hidden characters. A work that fills the disk is stopped, and one that fails in an unexpected
  way always gives an answer.
- The browser now refuses to run anything in a page that is not one of Office's own files, even if it got into an answer.
- Corrected: saving something and opening another page at once took you back to the first one.

Update the site first and then the runner, and its service with `runner/install.sh`, which now limits how many processes the
agents can start and keeps working when memory runs out. With an earlier runner, agents only read. Database changes: `0024`,
the changes of the agents, the permission of each one and the test command of each project, and `0025`, their pictures.

## 0.16.0 · 2027-01-01

- Every request is a thread, a conversation that you can go on with at any time. Write at the end of it and the team goes
  on from there, with a new maximum of tokens. Nobody has to send a new request because the last one ended.
- One message wakes one agent: the project manager, or the one you name with an @, such as `@Development`, or choose in the
  list. **Nobody, just a note** keeps what you say without spending anything. What you write while somebody works is read
  in the next step.
- Send pictures with any message, such as a screenshot of an error: choose them, take a photo or paste them. The browser
  makes them smaller, and Office keeps its own copy without the place, the date or any other data of the file.
- Agents receive the first message, the latest ones and the notes of the work in progress, never the whole thread. Claude
  opens only the pictures it needs, and Codex receives only the new ones.
- A project can have several requests in the queue. They are done in the order they arrived.
- Threads shows every conversation, the one that moved last first, and its search also finds what was answered.
- New projects no longer ask before a department hires. The maximum of tokens and the number of specialists are the limit.
  Projects that already asked keep asking until you change it in their team.

Update the site first and then the runner: with an earlier one, threads that have ended cannot go on and pictures are
refused. Database changes: `0022`, the number and the rounds of each thread and the pictures, and `0023`, which gives a
thread to every question that had none.

## 0.15.0 · 2027-01-01

- Red numbers show where you are needed: on the button, then on the tab, and a red edge on the thing itself. They go out
  when you solve it, also in other open windows. What can wait, such as a newer program, is listed but not counted.
- Answers you have not opened are marked and counted. Opening one puts its number out.
- The project you choose stays chosen: it filters the buttons of the Dashboard, their numbers and every list they open.
  The choice is always in the same place, and **See all** says how many things wait in the other projects.
- Going back in a project was missing from what needs you. Now it is there, and you get a notice when the server takes
  more than a minute to look.
- The first page is called Dashboard.
- Corrected: when Office was busy, the server did not send again the result of going back.

Database changes: `0021`, when the owner opened each answer. The ones from before count as read.

## 0.14.0 · 2027-01-01

- Go back from any browser: in the history of a project, undo one change or return to a point. You see the files and their
  lines first, and confirm with the phone code. It adds one more change, so nothing leaves the history and you can undo
  that too. Work that was not in Git is kept first in a branch of its own. It uses no tokens.
- Only for projects that live in the projects folder of the server. The others stay read only.
- Corrected: in the history, the titles of the days were drawn over the branches since 0.10.0.

Database changes: `0020`, the requests to go back and whether a server allows them.

## 0.13.0 · 2027-01-01

- The agents can have their own copies of Claude and Codex, apart from the ones in the terminal. Office says when there
  is a newer one, `dch-runner update` brings it and checks it before any agent uses it, and the copy from before can be
  put back from Settings with the phone code. Nothing can be installed from the web.
- Spending by account in place of by provider: each subscription has its own figures, also when several are from the
  same provider.
- Each agent shows which account it uses, with a mark of its provider. An account can have its own logo: choose it in
  Settings, under Accounts.
- Spending says what an Office dollar is without opening the help.

Database changes: `0018`, the version of a program to go back to, and `0019`, the logo of an account.

## 0.12.0 · 2026-12-31

- A weekly budget for each project, in Office dollars. It starts again every Monday, and you can add to it for one week
  only. When it is used up, new work of that project waits and the others carry on.
- What each project has spent since Monday is on its page, in the list of projects and in Spending.
- The table of subscriptions fits on a computer, and on a phone each subscription is a card.
- A server can change its name in Settings.

Database changes: `0017`, the weekly budget of each project.

## 0.11.0 · 2026-12-31

- A new arrangement with the same colours. Settings, projects, Spending and Questions are split into tabs, each with
  its own address. A computer shows menus, people and details beside the work; a phone shows one thing at a time.
- Threads works like a mailbox: the list on one side and the open one on the other. A phone shows one or the other.
- Every long list goes by pages, with its total in sight and nothing cut in silence. Threads, Questions and Decisions
  can be searched, and what needs review leads to the next one.
- Spending by provider, with what each request and each useful answer cost.
- Subscriptions, inside Spending: the tokens taken out of each one, what they are worth at public prices next to what
  you pay, and whether the plan gives more or less than before.

Database changes: `0016`, the monthly price of each account.

## 0.10.1 · 2026-12-31

- The dates under the Spending chart are whole and apart from each other. The last one was cut, most of all on a phone.

## 0.10.0 · 2026-12-31

- Spending: where the work went by day, project, agent and model, in Office dollars. No model takes part in it.
- Each step keeps what it cost at that day's public prices, and pages show that instead of tokens.
- Say with one tap whether an answer was useful, and see what each useful answer really cost.
- Office works out what each account's plan is worth, from how its counters move with each step.

Database changes: `0015`. It also prices the work done before.

## 0.9.0 · 2026-12-31

- Start an empty project from Office, or link one that already exists on the server, inside one projects folder.
- Notices on the owner's phones and computers, also with the site closed, and a sound for each project.
- A photo for each agent, shown wherever it works or writes to you.
- A daily copy of the database, checked and kept for 14 days. One was restored as a test.
- Plans open the files they change. Only the owner's answers become decisions.
- The project manager can no longer answer when nothing is known yet: it passes the work on.
- After signing in from a notice, you go to the request it was about.
- The version shows in Settings.

Database changes: `0012` to `0014`.

## 0.8.0 · 2026-12-31

- Goals, criteria, questions and decisions inside each project. The earlier agent API is gone.
- Each account shows who uses it, and its agents can move to another one.
- ChatGPT accounts report how much of their plan is used.

It includes 0.7.0, which was never in use on its own.

## 0.6.0 · 2026-12-31

- Branches and latest changes of each project.

## 0.5.0 · 2026-12-31

- A project manager and departments that hire specialists, with a notebook shared by the project.
- Answers with tables and code.

## 0.4.0 · 2026-12-30

- Several agents work on one request in turns.

## 0.3.0 · 2026-12-30

- A team for each project, and maximums for the 5-hour and weekly limits of each account.

## 0.2.0 · 2026-12-30

- Servers, accounts and agents are managed from the site, now in English and called Dev Office.

## 0.1.0 · 2026-12-30

- Private site with password, Turnstile and phone code. A runner that only reads, for Claude accounts.
