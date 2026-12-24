import asyncio
import json

import asyncpg
import websockets
from conftest import DATABASE_URL


def live_address(base, queue):
    return f"{base.replace('http', 'ws')}{queue.path}/live"


async def next_view(socket):
    while True:
        message = json.loads(await asyncio.wait_for(socket.recv(), 5))
        if "ping" not in message:
            return message


async def wait_until(socket, true):
    while not true(view := await next_view(socket)):
        pass
    return view


def test_a_change_on_one_server_reaches_a_screen_on_the_other(queue, servers):
    async def run():
        token = await asyncio.to_thread(queue.join, "Ana")
        async with websockets.connect(live_address(servers[1], queue)) as student:
            await student.send(json.dumps({"token": token}))
            assert (await next_view(student))["me"]["ahead"] == 0
            await asyncio.to_thread(queue.next, "Dee")
            seen = await wait_until(student, lambda view: view["me"]["state"] == "helping")
            assert seen["me"]["helper"] == "Dee"
            assert "tickets" not in seen

    asyncio.run(run())


def test_staff_screen(queue, servers):
    async def run():
        async with websockets.connect(live_address(servers[0], queue)) as staff:
            await staff.send(json.dumps({"staff_key": queue.key}))
            assert (await next_view(staff))["tickets"] == []
            await asyncio.to_thread(queue.join, "Ana", "pointers")
            seen = await wait_until(staff, lambda view: view["tickets"])
            assert (seen["tickets"][0]["student"], seen["tickets"][0]["topic"]) == ("Ana", "pointers")

    asyncio.run(run())


def test_refused_and_deleted(queue, servers):
    async def closed_with(first_message, address=None):
        async with websockets.connect(address or live_address(servers[0], queue)) as socket:
            await socket.send(first_message)
            await socket.wait_closed()
            return socket.close_code

    async def run():
        assert await closed_with('{"staff_key": "wrong"}') == 4403
        assert await closed_with("not json") == 4400
        assert await closed_with("[]") == 4400
        assert await closed_with('{"token": 5}') == 4400
        nowhere = live_address(servers[0], queue).replace(queue.code, "NOPE")
        assert await closed_with("{}", nowhere) == 4404
        async with websockets.connect(live_address(servers[1], queue)) as socket:
            await socket.send("{}")
            await next_view(socket)
            await asyncio.to_thread(queue.http.delete, queue.path, headers=queue.staff_headers)
            await asyncio.wait_for(socket.wait_closed(), 5)
            assert socket.close_code == 4404

    asyncio.run(run())


def test_screens_catch_up_after_the_database_drops_the_listener(queue, servers):
    """Changes made while nobody is listening are not announced again, so the server has to look."""

    async def run():
        async with websockets.connect(live_address(servers[0], queue)) as screen:
            await screen.send("{}")
            assert (await next_view(screen))["waiting"] == 0
            db = await asyncpg.connect(DATABASE_URL)
            try:
                # Cut off every listener and add a student before they are back.
                await db.execute(
                    """SELECT pg_terminate_backend(pid) FROM pg_stat_activity
                       WHERE pid <> pg_backend_pid() AND datname = current_database() AND query ILIKE 'LISTEN%'"""
                )
                await db.execute(
                    """INSERT INTO tickets (queue_id, token_hash, student, topic)
                       SELECT id, '\\x00', 'Ana', '' FROM queues WHERE code = $1""",
                    queue.code,
                )
            finally:
                await db.close()
            await wait_until(screen, lambda view: view["waiting"] == 1)

    asyncio.run(run())
