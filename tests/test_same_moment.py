"""What happens when people press buttons at the same moment. These talk to the database directly."""

import asyncio
import secrets
from collections import Counter

import asyncpg
import pytest
from conftest import DATABASE_URL

from server import line


def with_queue(test, students=0, connections=20):
    async def run():
        async with asyncpg.create_pool(DATABASE_URL, min_size=connections, max_size=connections) as pool:
            created = await line.create_queue(pool, "Rush")
            queue = await line.find_queue(pool, created["code"])
            async with pool.acquire() as db:
                for number in range(students):
                    await line.join(db, queue["id"], secrets.token_urlsafe(16), f"S{number}", "")
            try:
                return await test(pool, queue["id"])
            finally:
                await line.delete_queue(pool, queue["id"])

    return asyncio.run(run())


async def on_own_connection(pool, action, *args):
    async with pool.acquire() as db:
        return await action(db, *args)


async def states(pool, queue):
    return Counter(await pool.fetchval("SELECT array_agg(state) FROM tickets WHERE queue_id = $1", queue) or [])


@pytest.mark.usefixtures("servers")
@pytest.mark.parametrize("students", [20, 12])
def test_helpers_never_get_the_same_student(students):
    async def rush(pool, queue):
        called = await asyncio.gather(
            *(on_own_connection(pool, line.call_next, queue, f"H{n}", None) for n in range(20))
        )
        got = [ticket for ticket in called if ticket]
        assert len(got) == len(set(got)) == students
        assert await states(pool, queue) == {"helping": students}

    for _ in range(10):
        with_queue(rush, students)


@pytest.mark.usefixtures("servers")
def test_a_hanging_request_does_not_hold_up_other_helpers():
    async def check(pool, queue):
        async with pool.acquire() as slow, slow.transaction():
            first = await line.call_next(slow, queue, "Dee", None)  # not committed until the end of this block
            second = await asyncio.wait_for(on_own_connection(pool, line.call_next, queue, "Eve", None), 2)
            assert second and second != first

    with_queue(check, students=2, connections=2)


@pytest.mark.usefixtures("servers")
def test_one_helper_pressing_next_ten_times_calls_one_student():
    async def rush(pool, queue):
        results = await asyncio.gather(
            *(on_own_connection(pool, line.call_next, queue, "Dee", None) for _ in range(10)), return_exceptions=True
        )
        assert sum(isinstance(r, int) for r in results) == 1
        assert sum(isinstance(r, line.Refused) for r in results) == 9
        assert await states(pool, queue) == {"helping": 1, "waiting": 9}

    for _ in range(10):
        with_queue(rush, students=10)


@pytest.mark.usefixtures("servers")
def test_one_student_joining_ten_times_gets_one_place():
    async def rush(pool, queue):
        token = secrets.token_urlsafe(16)
        await asyncio.gather(*(on_own_connection(pool, line.join, queue, token, "Ana", "") for _ in range(10)))
        assert await states(pool, queue) == {"waiting": 1}

    with_queue(rush)


@pytest.mark.usefixtures("servers")
def test_leaving_while_being_called():
    """Either the student left or they were called. Never both, and nobody is lost."""

    async def rush(pool, queue):
        token = secrets.token_urlsafe(16)
        async with pool.acquire() as db:
            await line.join(db, queue, token, "Ana", "")
        called, _ = await asyncio.gather(
            on_own_connection(pool, line.call_next, queue, "Dee", None),
            on_own_connection(pool, line.leave, queue, token),
        )
        assert await states(pool, queue) == {"helping" if called else "left": 1}

    for _ in range(20):
        with_queue(rush, connections=2)


@pytest.mark.usefixtures("servers")
def test_wait_estimate():
    async def check(pool, queue):
        async with pool.acquire() as db:
            token = secrets.token_urlsafe(16)

            async def helped(minutes):
                await db.execute(
                    """INSERT INTO tickets (queue_id, token_hash, student, topic, state, helper, called_at, finished_at)
                       VALUES ($1, $2, 'S', '', 'done', 'Dee', now() - $3 * interval '1 minute', now())""",
                    queue, secrets.token_bytes(8), minutes,
                )

            async def estimate():
                return (await line.view(db, queue, token))["me"]["minutes"]

            await line.join(db, queue, secrets.token_urlsafe(16), "First", "")
            await line.join(db, queue, secrets.token_urlsafe(16), "Second", "")
            await line.join(db, queue, token, "Ana", "")
            await line.call_next(db, queue, "Dee", None)
            for minutes in (6, 6, 6, 170):  # the last helper forgot to press Done
                await helped(minutes)
            assert await estimate() is None
            await helped(6)
            assert await estimate() == 12  # one ahead, one helper, six minutes each
            await line.join(db, queue, secrets.token_urlsafe(16), "Third", "")
            await line.call_next(db, queue, "Eve", None)
            assert await estimate() == 3  # nobody ahead, two helpers

    with_queue(check)
