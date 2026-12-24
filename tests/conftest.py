import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parent.parent
DATABASE_URL = os.environ.get("DATABASE_URL")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def serve(**settings):
    """Runs the real server with these environment variables."""
    if not DATABASE_URL:
        pytest.exit("Set DATABASE_URL to a PostgreSQL database the tests can use.", 2)
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server.main:app", "--port", str(port), "--log-level", "warning"],
        cwd=ROOT,
        env=os.environ | {name: str(value) for name, value in settings.items()},
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            try:
                httpx.get(f"{base}/api/about")
                break
            except httpx.TransportError:
                time.sleep(0.1)
        else:
            pytest.exit("The server didn't start.", 2)
        yield base
    finally:
        process.terminate()
        process.wait(10)


@pytest.fixture(scope="session")
def servers():
    """Two server processes on one database, because that's what the live updates have to survive."""
    loose = {"REQUESTS_PER_MINUTE": 100_000, "QUEUES_PER_HOUR": 100_000}
    with serve(**loose) as one, serve(**loose) as two:
        yield [one, two]


class Queue:
    """A queue on a running server, and the requests people make to it."""

    def __init__(self, base):
        self.base = base
        self.http = httpx.Client(base_url=base)
        created = self.http.post("/api/queues", json={"name": "CS 111"}).raise_for_status().json()
        self.code, self.key = created["code"], created["staff_key"]
        self.path = f"/api/queues/{self.code}"
        self.staff_headers = {"X-Staff-Key": self.key}

    def join(self, student, topic="", token=None):
        token = token or secrets.token_urlsafe(16)
        reply = self.http.post(
            f"{self.path}/tickets", json={"student": student, "topic": topic}, headers={"X-Ticket-Token": token}
        )
        assert reply.status_code == 204, reply.text
        return token

    def leave(self, token):
        return self.http.delete(f"{self.path}/tickets/mine", headers={"X-Ticket-Token": token})

    def next(self, helper, finishing=None):
        return self.http.post(
            f"{self.path}/next", json={"helper": helper, "finishing": finishing}, headers=self.staff_headers
        )

    def act(self, ticket, action):
        return self.http.post(f"{self.path}/tickets/{ticket}/{action}", headers=self.staff_headers)

    def set_open(self, is_open):
        return self.http.patch(self.path, json={"open": is_open}, headers=self.staff_headers)

    def staff(self):
        return self.http.get(self.path, headers=self.staff_headers).raise_for_status().json()

    def mine(self, token):
        return self.http.get(self.path, headers={"X-Ticket-Token": token}).raise_for_status().json()["me"]

    def line(self, state="waiting"):
        return [t["student"] for t in self.staff()["tickets"] if t["state"] == state]


@pytest.fixture
def queue(servers):
    q = Queue(servers[0])
    yield q
    q.http.delete(q.path, headers=q.staff_headers)
    q.http.close()
