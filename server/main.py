import asyncio
import hmac
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import asyncpg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from . import line, settings
from .limits import Limits
from .live import Live

log = logging.getLogger("uvicorn.error")
WEB = Path(__file__).parent.parent / "web" / "dist"
SCHEMA = Path(__file__).with_name("schema.sql")

# Quiet connections are pinged, because some proxies drop them after a minute.
PING_SECONDS = 25


def text(shortest, longest):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=shortest, max_length=longest)]


class NewQueue(BaseModel):
    name: text(1, 80)
    # Adds a few made-up students, for someone trying it alone.
    sample: bool = False


class NewTicket(BaseModel):
    student: text(1, 60)
    topic: text(0, 200) = ""


class Next(BaseModel):
    helper: text(1, 60)
    finishing: int | None = None


class QueueChange(BaseModel):
    open: bool


async def delete_old_queues(pool):
    while True:
        try:
            deleted = await line.delete_old(pool, settings.DELETE_AFTER_HOURS)
            if deleted:
                log.info("Deleted %s old queues", deleted)
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError, asyncio.TimeoutError) as error:
            log.warning("Couldn't delete old queues: %s", error)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    async with asyncpg.create_pool(settings.DATABASE_URL, min_size=1, max_size=10) as pool:
        async with pool.acquire() as db, db.transaction():
            # Two server processes starting together would trip over each other's CREATEs.
            await db.execute("SELECT pg_advisory_xact_lock(7401)")
            await db.execute(SCHEMA.read_text())
        app.state.pool = pool
        app.state.live = Live(settings.DATABASE_URL)
        await app.state.live.start()
        cleaner = asyncio.create_task(delete_old_queues(pool)) if settings.DELETE_AFTER_HOURS else None
        yield
        if cleaner:
            cleaner.cancel()
        await app.state.live.stop()


app = FastAPI(title="Office Hours Queue", lifespan=lifespan)
app.add_middleware(
    Limits,
    per_minute=settings.REQUESTS_PER_MINUTE,
    queues_per_hour=settings.QUEUES_PER_HOUR,
    screens=settings.MOST_SCREENS,
    address_header=settings.ADDRESS_HEADER,
)


@app.exception_handler(line.Refused)
async def refused(_request, error):
    return JSONResponse({"detail": str(error)}, status_code=409)


async def the_queue(code: str, request: Request):
    queue = await line.find_queue(request.app.state.pool, code)
    if queue is None:
        raise HTTPException(404, "There is no queue with that code.")
    return queue


def is_staff(queue, key):
    return bool(key) and hmac.compare_digest(queue["staff_key_hash"], line.digest(key))


async def staff_queue(queue=Depends(the_queue), x_staff_key: Annotated[str | None, Header()] = None):
    if not is_staff(queue, x_staff_key):
        raise HTTPException(403, "That needs the staff link.")
    return queue


Token = Annotated[str, Header(alias="X-Ticket-Token", min_length=20, max_length=100)]


@app.post("/api/queues", status_code=201)
async def create_queue(body: NewQueue, request: Request):
    async with request.app.state.pool.acquire() as db:
        return await line.create_queue(db, body.name, body.sample)


@app.get("/api/about")
async def about():
    return {"delete_after_hours": settings.DELETE_AFTER_HOURS}


@app.get("/api/queues/{code}")
async def read_queue(
    request: Request,
    queue=Depends(the_queue),
    x_staff_key: Annotated[str | None, Header()] = None,
    x_ticket_token: Annotated[str | None, Header()] = None,
):
    if x_staff_key and not is_staff(queue, x_staff_key):
        raise HTTPException(403, "That staff link doesn't work.")
    async with request.app.state.pool.acquire() as db:
        return await line.view(db, queue["id"], x_ticket_token, bool(x_staff_key))


@app.post("/api/queues/{code}/tickets", status_code=204)
async def join(body: NewTicket, token: Token, request: Request, queue=Depends(the_queue)):
    async with request.app.state.pool.acquire() as db:
        await line.join(db, queue["id"], token, body.student, body.topic)


@app.delete("/api/queues/{code}/tickets/mine", status_code=204)
async def leave(token: Token, request: Request, queue=Depends(the_queue)):
    await line.leave(request.app.state.pool, queue["id"], token)


@app.post("/api/queues/{code}/next")
async def call_next(body: Next, request: Request, queue=Depends(staff_queue)):
    async with request.app.state.pool.acquire() as db:
        return {"called": await line.call_next(db, queue["id"], body.helper, body.finishing)}


@app.post("/api/queues/{code}/tickets/{ticket_id}/done", status_code=204)
async def finish(ticket_id: int, request: Request, queue=Depends(staff_queue)):
    await line.finish(request.app.state.pool, queue["id"], ticket_id)


@app.post("/api/queues/{code}/tickets/{ticket_id}/not-here", status_code=204)
async def not_here(ticket_id: int, request: Request, queue=Depends(staff_queue)):
    await line.not_here(request.app.state.pool, queue["id"], ticket_id)


@app.patch("/api/queues/{code}", status_code=204)
async def change_queue(body: QueueChange, request: Request, queue=Depends(staff_queue)):
    await line.set_open(request.app.state.pool, queue["id"], body.open)


@app.delete("/api/queues/{code}", status_code=204)
async def delete_queue(request: Request, queue=Depends(staff_queue)):
    await line.delete_queue(request.app.state.pool, queue["id"])


@app.websocket("/api/queues/{code}/live")
async def live(socket: WebSocket, code: str):
    """Sends this person's view of the queue now and after every change.

    The first message from the browser says who it is. Keys stay out of the address, because
    addresses end up in server logs.
    """
    await socket.accept()
    pool = socket.app.state.pool
    try:
        hello = json.loads(await asyncio.wait_for(socket.receive_text(), 10))
        key, token = hello.get("staff_key"), hello.get("token")
        if not all(value is None or isinstance(value, str) for value in (key, token)):
            raise ValueError
    except (TimeoutError, ValueError, AttributeError, KeyError):
        return await socket.close(4400)
    except WebSocketDisconnect:
        return
    queue = await line.find_queue(pool, code)
    if queue is None:
        return await socket.close(4404)
    if key and not is_staff(queue, key):
        return await socket.close(4403)

    async def send_views():
        # Start watching before the first look, or a change in between would be missed.
        with socket.app.state.live.watch(queue["id"]) as changed:
            changed.set()
            while True:
                try:
                    await asyncio.wait_for(changed.wait(), PING_SECONDS)
                except TimeoutError:
                    await socket.send_json({"ping": True})
                    continue
                changed.clear()
                async with pool.acquire() as db:
                    view = await line.view(db, queue["id"], token, bool(key))
                if view is None:
                    return await socket.close(4404)
                await socket.send_json(jsonable_encoder(view))

    async def wait_for_close():
        while (await socket.receive())["type"] != "websocket.disconnect":
            pass

    tasks = [asyncio.create_task(send_views()), asyncio.create_task(wait_for_close())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if not isinstance(task.exception(), (WebSocketDisconnect, RuntimeError, type(None))):
                raise task.exception()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB, html=True))
