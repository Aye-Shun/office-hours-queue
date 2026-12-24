"""What a public server needs: limits, clean-up and hosted databases' addresses."""

import asyncio
import json
import secrets

import httpx
import pytest
import websockets
from conftest import serve
from test_same_moment import with_queue

from server import line
from server.settings import usable_address


def start_queue(base, address="1.1.1.1"):
    return httpx.post(f"{base}/api/queues", json={"name": "CS 111"}, headers={"X-Real-Visitor": address})


def test_each_address_has_its_own_limits():
    with serve(QUEUES_PER_HOUR=2, REQUESTS_PER_MINUTE=20, ADDRESS_HEADER="X-Real-Visitor") as base:
        assert [start_queue(base).status_code for _ in range(3)] == [201, 201, 429]
        assert start_queue(base, "2.2.2.2").status_code == 201
        codes = [
            httpx.get(f"{base}/api/about", headers={"X-Real-Visitor": "3.3.3.3"}).status_code for _ in range(22)
        ]
        assert codes.count(200) >= 20 and 429 in codes
        assert httpx.get(f"{base}/api/about", headers={"X-Real-Visitor": "4.4.4.4"}).status_code == 200


def test_a_made_up_header_does_not_get_around_the_limit():
    with serve(QUEUES_PER_HOUR=1) as base:
        assert start_queue(base, "1.1.1.1").status_code == 201
        assert start_queue(base, "2.2.2.2").status_code == 429


def test_limit_on_open_screens():
    async def run(base, code):
        address = f"{base.replace('http', 'ws')}/api/queues/{code}/live"
        async with websockets.connect(address) as one, websockets.connect(address):
            with pytest.raises(websockets.InvalidStatus):
                await websockets.connect(address)
            await one.close()
            await asyncio.sleep(0.3)
            async with websockets.connect(address) as again:
                await again.send("{}")
                assert json.loads(await again.recv())["name"] == "CS 111"

    with serve(MOST_SCREENS=2) as base:
        asyncio.run(run(base, start_queue(base).json()["code"]))


def test_big_requests_are_refused(servers):
    reply = httpx.post(f"{servers[0]}/api/queues", json={"name": "a" * 5000})
    assert reply.status_code == 413
    # No length given up front.
    assert httpx.post(f"{servers[0]}/api/queues", content=iter([b"{}"])).status_code == 413


@pytest.mark.usefixtures("servers")
def test_only_quiet_queues_are_deleted():
    async def check(pool, queue):
        async def age(hours):
            await pool.execute("UPDATE queues SET created_at = now() - $2 * interval '1 hour' WHERE id = $1", queue, hours)

        async def exists():
            await line.delete_old(pool, 24)
            return await pool.fetchval("SELECT true FROM queues WHERE id = $1", queue) or False

        await age(23)
        assert await exists()
        await age(48)
        async with pool.acquire() as db:
            await line.join(db, queue, secrets.token_urlsafe(16), "Ana", "")
        assert await exists()  # old, but someone joined just now
        await pool.execute("UPDATE tickets SET joined_at = now() - interval '25 hours' WHERE queue_id = $1", queue)
        assert not await exists()
        assert await pool.fetchval("SELECT count(*) FROM tickets WHERE queue_id = $1", queue) == 0

    with_queue(check)


def test_the_server_deletes_old_queues_by_itself(servers):
    import asyncpg
    from conftest import DATABASE_URL

    code = start_queue(servers[0]).json()["code"]

    async def make_old():
        db = await asyncpg.connect(DATABASE_URL)
        await db.execute("UPDATE queues SET created_at = now() - interval '900 hours' WHERE code = $1", code)
        await db.close()

    asyncio.run(make_old())
    with serve(DELETE_AFTER_HOURS=800) as base:
        assert httpx.get(f"{base}/api/about").json() == {"delete_after_hours": 800}
        for _ in range(30):
            status = httpx.get(f"{base}/api/queues/{code}").status_code
            if status == 404:
                break
    assert status == 404


@pytest.mark.usefixtures("servers")
def test_a_full_queue(monkeypatch):
    monkeypatch.setattr(line, "LONGEST_LINE", 2)

    async def check(pool, queue):
        async with pool.acquire() as db:
            with pytest.raises(line.Refused, match="full"):
                await line.join(db, queue, secrets.token_urlsafe(16), "Third", "")

    with_queue(check, students=2)


def test_database_addresses():
    neon = "postgresql://me:p%40ss@ep-cool-1-pooler.us-east-2.aws.neon.tech/db?sslmode=require&channel_binding=require"
    assert usable_address(neon) == "postgresql://me:p%40ss@ep-cool-1.us-east-2.aws.neon.tech/db?sslmode=require"
    plain = "postgresql://postgres:postgres@localhost:5432/postgres"
    assert usable_address(plain) == plain
