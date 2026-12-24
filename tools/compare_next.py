"""Three ways to write "call the next student", with 20 helpers pressing the button at once.

The second column is about one slow request: a helper's transaction picks a student and then
hangs for a second before it commits. How long do the other 19 wait for theirs?

    DATABASE_URL=postgresql://... python tools/compare_next.py

It works in a temporary schema of its own and removes it afterwards.
"""

import asyncio
import os
import sys
import time

import asyncpg

HELPERS = STUDENTS = 20
ROUNDS = 50
HANG_SECONDS = 1

FIRST = "SELECT id FROM line WHERE state = 'waiting' ORDER BY id LIMIT 1"
TAKE = "UPDATE line SET state = 'helping' WHERE id = $1"


async def read_then_update(db):
    async with db.transaction():
        student = await db.fetchval(FIRST)
        if student:
            await db.execute(TAKE, student)
        return student


async def for_update(db):
    async with db.transaction():
        student = await db.fetchval(FIRST + " FOR UPDATE")
        if student:
            await db.execute(TAKE, student)
        return student


async def skip_locked(db):
    async with db.transaction():
        student = await db.fetchval(FIRST + " FOR UPDATE SKIP LOCKED")
        if student:
            await db.execute(TAKE, student)
        return student


async def fill(pool):
    await pool.execute("TRUNCATE line")
    await pool.execute("INSERT INTO line SELECT n, 'waiting' FROM generate_series(1, $1::int) AS n", STUDENTS)


async def rush(pool, helpers, way):
    """Returns how many presses got a student somebody else also got."""
    await fill(pool)
    called = await asyncio.gather(*(way(db) for db in helpers))
    got = [student for student in called if student]
    return len(got) - len(set(got))


async def slowest_behind_a_hang(pool, helpers, way):
    await fill(pool)
    slow, *others = helpers
    hang = slow.transaction()
    await hang.start()
    await way(slow)  # a transaction inside a transaction, so this doesn't commit yet

    async def timed(db):
        start = time.perf_counter()
        await way(db)
        return time.perf_counter() - start

    waiting = [asyncio.create_task(timed(db)) for db in others]
    await asyncio.sleep(HANG_SECONDS)
    await hang.commit()
    return max(await asyncio.gather(*waiting))


async def main():
    url = os.environ.get("DATABASE_URL") or sys.exit("Set DATABASE_URL first.")
    schema = f"compare_next_{os.getpid()}"
    settings = {"search_path": schema}
    async with asyncpg.create_pool(
        url, min_size=HELPERS + 1, max_size=HELPERS + 1, server_settings=settings
    ) as pool:
        await pool.execute(f"CREATE SCHEMA {schema}")
        try:
            await pool.execute("CREATE TABLE line (id int PRIMARY KEY, state text NOT NULL)")
            print(f"{'':18}{'student already taken':>23}{'slowest behind a hang':>25}")
            helpers = [await pool.acquire() for _ in range(HELPERS)]
            for way in (read_then_update, for_update, skip_locked):
                shared = sum([await rush(pool, helpers, way) for _ in range(ROUNDS)])
                slowest = max([await slowest_behind_a_hang(pool, helpers, way) for _ in range(3)])
                print(f"{way.__name__:18}{f'{shared} of {ROUNDS * HELPERS}':>23}{f'{slowest * 1000:.0f} ms':>25}")
            for db in helpers:
                await pool.release(db)
        finally:
            await pool.execute(f"DROP SCHEMA {schema} CASCADE")


asyncio.run(main())
