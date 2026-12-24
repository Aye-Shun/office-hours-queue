"""Everything that reads or changes the line, as SQL."""

import hashlib
import secrets

import asyncpg

# No 0/O, 1/I/L or U, so a code can be read out loud or copied off a whiteboard.
CODE_LETTERS = "23456789ABCDEFGHJKMNPQRSTVWXYZ"

LONGEST_LINE = 300

SAMPLE_STUDENTS = (("Ana", "Segfault in problem 3"), ("Tomás", "Deleting from a linked list"), ("Lena", "Project 2 setup"))


class Refused(Exception):
    """The request makes sense, but not right now. Becomes a 409."""


def digest(secret):
    # Keys and tokens are 128 random bits, so a plain hash is enough.
    return hashlib.sha256(secret.encode()).digest()


async def create_queue(db, name, sample=False):
    staff_key = secrets.token_urlsafe(16)
    while True:
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(6))
        created = await db.fetchval(
            """INSERT INTO queues (code, name, staff_key_hash) VALUES ($1, $2, $3)
               ON CONFLICT (code) DO NOTHING RETURNING id""",
            code, name, digest(staff_key),
        )
        if created:
            for student, topic in SAMPLE_STUDENTS if sample else ():
                await join(db, created, secrets.token_urlsafe(16), student, topic)
            return {"code": code, "staff_key": staff_key}


async def find_queue(db, code):
    return await db.fetchrow("SELECT * FROM queues WHERE code = $1", code.upper())


async def join(db, queue_id, token, student, topic):
    """Add a student. Sending the same token again changes nothing, so a double click is safe."""
    async with db.transaction():
        # The lock waits for a "close" that is being saved, and makes a later one wait for this.
        is_open = await db.fetchval("SELECT is_open FROM queues WHERE id = $1 FOR SHARE", queue_id)
        already = await db.fetchval(
            """SELECT true FROM tickets
               WHERE queue_id = $1 AND token_hash = $2 AND state IN ('waiting', 'helping')""",
            queue_id, digest(token),
        )
        if already:
            return
        if not is_open:
            raise Refused("This queue is closed.")
        waiting = await db.fetchval(
            "SELECT count(*) FROM tickets WHERE queue_id = $1 AND state = 'waiting'", queue_id
        )
        if waiting >= LONGEST_LINE:
            raise Refused("This queue is full.")
        await db.execute(
            """INSERT INTO tickets (queue_id, token_hash, student, topic) VALUES ($1, $2, $3, $4)
               ON CONFLICT (queue_id, token_hash) WHERE state IN ('waiting', 'helping') DO NOTHING""",
            queue_id, digest(token), student, topic,
        )


async def leave(db, queue_id, token):
    """Take a waiting student out of the line. Once a helper has called them, only the helper can finish."""
    await db.execute(
        """UPDATE tickets SET state = 'left', finished_at = now()
           WHERE queue_id = $1 AND token_hash = $2 AND state = 'waiting'""",
        queue_id, digest(token),
    )


async def call_next(db, queue_id, helper, finishing):
    """Finish the student `helper` is with and call the next one. Returns the new ticket's id, or None.

    `finishing` is the ticket the helper's screen showed. If that isn't who they are with, the
    screen was out of date (a double click, or a second tab) and nothing happens.
    """
    try:
        async with db.transaction():
            current = await db.fetchval(
                """SELECT id FROM tickets WHERE queue_id = $1 AND helper = $2 AND state = 'helping'
                   FOR UPDATE""",
                queue_id, helper,
            )
            if current != finishing:
                raise Refused("Your screen was out of date. Check who you're with and try again.")
            if current:
                await db.execute(
                    "UPDATE tickets SET state = 'done', finished_at = now() WHERE id = $1", current
                )
            return await db.fetchval(
                """UPDATE tickets SET state = 'helping', helper = $2, called_at = now()
                   WHERE id = (
                       SELECT id FROM tickets WHERE queue_id = $1 AND state = 'waiting'
                       ORDER BY place LIMIT 1
                       FOR UPDATE SKIP LOCKED
                   )
                   RETURNING id""",
                queue_id, helper,
            )
    except asyncpg.UniqueViolationError:
        # The same helper pressed Next twice at the same moment. one_student_per_helper let one through.
        raise Refused("You already called someone.") from None


async def finish(db, queue_id, ticket_id):
    await _end_help(db, queue_id, ticket_id, "state = 'done', finished_at = now()")


async def not_here(db, queue_id, ticket_id):
    """Put a student who didn't show up at the end of the line."""
    await _end_help(
        db, queue_id, ticket_id,
        "state = 'waiting', helper = NULL, called_at = NULL, place = nextval('places')",
    )


async def _end_help(db, queue_id, ticket_id, change):
    changed = await db.fetchval(
        f"UPDATE tickets SET {change} WHERE queue_id = $1 AND id = $2 AND state = 'helping' RETURNING id",
        queue_id, ticket_id,
    )
    if not changed:
        raise Refused("That student isn't being helped any more.")


async def set_open(db, queue_id, is_open):
    await db.execute("UPDATE queues SET is_open = $2 WHERE id = $1", queue_id, is_open)


async def delete_queue(db, queue_id):
    await db.execute("DELETE FROM queues WHERE id = $1", queue_id)


async def delete_old(db, hours):
    """Delete queues nobody has joined, called or finished in for `hours`. Returns how many."""
    return await db.fetchval(
        """WITH gone AS (
               DELETE FROM queues WHERE created_at < now() - $1 * interval '1 hour' AND NOT EXISTS (
                   SELECT FROM tickets WHERE queue_id = queues.id
                   AND greatest(joined_at, called_at, finished_at) > now() - $1 * interval '1 hour'
               ) RETURNING id
           ) SELECT count(*) FROM gone""",
        hours,
    )


async def view(db, queue_id, token=None, staff=False):
    """What one person's screen shows, or None if the queue is gone.

    A student gets their own place and how many are waiting, and nobody else's name or topic.
    """
    # One snapshot, so the counts and the names can't come from different moments.
    async with db.transaction(isolation="repeatable_read", readonly=True):
        queue = await db.fetchrow("SELECT * FROM queues WHERE id = $1", queue_id)
        if queue is None:
            return None
        result = {"code": queue["code"], "name": queue["name"], "open": queue["is_open"]}
        counts = await db.fetchrow(
            """SELECT count(*) FILTER (WHERE state = 'waiting') AS waiting,
                      count(*) FILTER (WHERE state = 'helping') AS helping
               FROM tickets WHERE queue_id = $1 AND state IN ('waiting', 'helping')""",
            queue_id,
        )
        result.update(counts)
        if token:
            result["me"] = await _my_ticket(db, queue_id, token, counts["helping"])
        if staff:
            rows = await db.fetch(
                """SELECT id, student, topic, state, helper, joined_at, called_at FROM tickets
                   WHERE queue_id = $1 AND state IN ('waiting', 'helping') ORDER BY place""",
                queue_id,
            )
            result["tickets"] = [dict(row) for row in rows]
        return result


async def _my_ticket(db, queue_id, token, helping):
    ticket = await db.fetchrow(
        """SELECT state, place, helper FROM tickets WHERE queue_id = $1 AND token_hash = $2
           ORDER BY id DESC LIMIT 1""",
        queue_id, digest(token),
    )
    if ticket is None:
        return None
    mine = {"state": ticket["state"], "helper": ticket["helper"]}
    if ticket["state"] == "waiting":
        mine["ahead"] = await db.fetchval(
            "SELECT count(*) FROM tickets WHERE queue_id = $1 AND state = 'waiting' AND place < $2",
            queue_id, ticket["place"],
        )
        mine["minutes"] = await _wait_minutes(db, queue_id, mine["ahead"], helping)
    return mine


async def _wait_minutes(db, queue_id, ahead, helping):
    """A rough wait, or None until five students have been helped in the last three hours.

    It uses the median, because one helper who forgot to press Done would ruin an average.
    """
    row = await db.fetchrow(
        """SELECT count(*) AS n,
                  percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM finished_at - called_at)) AS median
           FROM (SELECT * FROM tickets
                 WHERE queue_id = $1 AND state = 'done' AND finished_at > now() - interval '3 hours'
                 ORDER BY finished_at DESC LIMIT 20) AS recent""",
        queue_id,
    )
    if row["n"] < 5 or not helping:
        return None
    return max(1, round((ahead + 1) * float(row["median"]) / helping / 60))
