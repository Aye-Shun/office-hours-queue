# Office Hours Queue

A line for office hours. Students join with a code and watch their place change as it happens. Helpers press one button to finish with a student and call the next.

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/screens-dark.png"><img src="docs/screens-light.png" alt="Three screens. A helper's page shows the student they are with, buttons to finish or call the next one, and four people waiting. A student's phone shows a large 2 and says one person is ahead. Another phone is solid green and says: Your turn. Dee is ready for you."></picture>

React, FastAPI and PostgreSQL, with live updates over WebSockets. The names in the picture are made up, and it hasn't been used in a real class yet.

## Run it

With Docker:

```sh
docker compose up --build
```

Then open <http://localhost:8000> and choose "Try it with sample students", or start an empty queue. The staff page links to the student page, so you can see both sides. There are no accounts: whoever has the staff link can run the queue.

## Two helpers, one student

Two helpers press Next at the same moment. They must not get the same student.

The obvious code reads the first person in line and then marks them as called. Both helpers can read before either one writes. This compares it with two versions that lock rows. 20 helpers press the button at once on a line of 20, 50 times over:

| How the next student is read | Student was already taken | Slowest wait behind a request that hangs for 1 s |
|---|---|---|
| Plain `SELECT` | 945 of 1,000 | 1.0 s |
| `SELECT … FOR UPDATE` | 0 | 1.0 s |
| `SELECT … FOR UPDATE SKIP LOCKED` | 0 | under 10 ms |

`FOR UPDATE` alone is correct. The trouble is that everyone waits for the first person's row, so one stuck request holds up every helper. With `SKIP LOCKED` they step past it to the next student. `python tools/compare_next.py` repeats the measurement, and the first two columns barely move between runs.

Pressing Next twice is a different problem, because the second click would finish a student who had only just sat down. So the button also sends who the helper's screen says they are with. If that's out of date, the server refuses and nobody is skipped. If both clicks arrive together, a unique index in [`schema.sql`](server/schema.sql) allows one student per helper and turns the second away.

## Keeping screens up to date

Every change to a queue makes PostgreSQL send a notification with the queue's number. Each server process listens, and sends the queue again to the screens that show it.

- PostgreSQL sends the notification when the change is committed. If the server sent it itself, a screen could look too early and keep showing the old line.
- It works with several server processes, since they all listen to the same database. The tests run two and put the helper and the students on different ones.
- Notifications aren't stored. If the listening connection drops, whatever happened meanwhile is missed, so after reconnecting every screen gets a fresh copy.

Each person is sent only what they may see. Students get their own place and the number waiting, never anyone else's name or question.

## Put it online

[`render.yaml`](render.yaml) sets it up on Render's free plan with a free Neon database:

1. Create a Neon project in AWS US East (N. Virginia) and copy its connection string.
2. Open [Render's setup page for this repo](https://render.com/deploy?repo=https://github.com/Aye-Shun/office-hours-queue) and paste the string as `DATABASE_URL`.

The free plan sleeps after 15 minutes without visitors and takes about a minute to wake up.

A public server needs some limits. By default one address can start 20 queues an hour and make 600 requests a minute, which leaves room for a class sharing one campus address. Behind a proxy, set `ADDRESS_HEADER` to a header the proxy always overwrites. Otherwise every visitor counts as one address. `DELETE_AFTER_HOURS` deletes queues nobody has used for that long.

## Where things are

- `server/line.py` has every query. `server/schema.sql` has the tables and the rules the database enforces.
- `server/live.py` listens for changes, and `server/main.py` has the routes.
- `server/limits.py` has the limits for a public server, and `server/settings.py` lists the settings.
- `web/src` has the React app. `useLive.js` keeps the connection open and reconnects.

## Tests

They need PostgreSQL 14 or newer, Python 3.11 or newer, Node 22 or newer, and Chrome for the browser tests.

```sh
cd web && npm ci && npm run build && cd ..
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres python -m pytest
```

Nothing is mocked. The tests press buttons at the same moment, cut the database connection while someone joins, and stop and restart the server under an open page. The browser tests give each person their own Chrome window. GitHub Actions runs them all and also starts the Docker version.

## Limits

- Helpers are told apart by name, so two helpers called Sam need to pick different names.
- Someone can join twice from two devices.
- Request limits are counted by each server process on its own, so two processes allow twice as much.
- Names and questions stay in the database until a helper deletes the queue, unless `DELETE_AFTER_HOURS` is set.
- The wait estimate only appears after five students have been helped in the last three hours, and it's rough.

[MIT](LICENSE)
