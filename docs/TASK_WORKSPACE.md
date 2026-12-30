# Work items in Dev Office

`/tasks/` lists the requests sent to agents. It started as a page with invented tasks. Those examples now live only in the public demo.

| Address | Shows |
| --- | --- |
| `/tasks/` | Requests, newest first, 15 per page |
| `/tasks/?status=open`, `review`, `done` or `failed` | One state |
| `/tasks/?mode=board` | The same requests in four columns |
| `project`, `agent`, `q` | Can be added to any of the above |

An unknown value is ignored. `dashboard/views.py` reads the jobs and never changes them. Stopping a request and deciding on a summary are POST forms with CSRF in `runners/views.py`. Afterwards they return to the screen where the button was.

`dashboard/tests.py` checks permissions, filters, search, paging and the return address. [Project cockpit](FRONTEND.md) describes the browser checks.
