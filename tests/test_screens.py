"""The whole thing in a real browser: one window per person. Needs Chrome and a built web/dist."""

import subprocess
import sys

import httpx
import pytest
from conftest import ROOT, free_port
from playwright.sync_api import Error, expect, sync_playwright

if not (ROOT / "web" / "dist").is_dir():
    pytest.skip("Build the web app first: cd web && npm ci && npm run build", allow_module_level=True)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        try:
            chrome = playwright.chromium.launch(channel="chrome")
        except Error as error:
            pytest.skip(f"Chrome didn't start: {error}")
        yield chrome
        chrome.close()


@pytest.fixture
def person(browser):
    """Opens a window with storage of its own and fails the test if the page logs an error."""
    contexts, problems = [], []

    def open_window(address, **options):
        context = browser.new_context(**options)
        contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.goto(address)
        return page

    yield open_window
    for context in contexts:
        context.close()
    assert problems == []


def join(page, name, topic=""):
    page.get_by_label("Your name").fill(name)
    page.get_by_label("What do you need help with?").fill(topic)
    page.get_by_role("button", name="Join the line").click()


def start_helping(page, name):
    page.get_by_label("Your name").fill(name)
    page.get_by_role("button", name="Start helping").click()


def test_an_hour_in_the_queue(person, servers):
    dee = person(servers[0])
    dee.get_by_label("Course or room").fill("CS 111")
    dee.get_by_role("button", name="Start queue").click()
    start_helping(dee, "Dee")
    expect(dee.get_by_role("heading", name="Nobody is waiting")).to_be_visible()
    code = dee.url.split("#/")[1].split("/")[0]

    # Students are on the other server process.
    ana, ben = (person(f"{servers[1]}/#/{code}") for _ in range(2))
    join(ana, "Ana", "Problem 3")
    expect(ana.get_by_role("heading", name="You’re next")).to_be_visible()
    join(ben, "Ben")
    expect(ben.get_by_role("heading", name="1 person ahead of you")).to_be_visible()
    expect(ben).to_have_title("#2 in line · CS 111")
    expect(dee.get_by_role("listitem")).to_contain_text(["Ana", "Ben"])
    assert "Ana" not in ben.content()

    dee.get_by_role("button", name="Call next student").click()
    expect(ana.get_by_role("heading", name="Your turn. Dee is ready for you.")).to_be_visible()
    expect(ben.get_by_role("heading", name="You’re next")).to_be_visible()
    expect(ben.get_by_text("You are number 1 in line.")).to_be_attached()

    ben.reload()
    expect(ben.get_by_role("heading", name="You’re next")).to_be_visible()

    dee.get_by_role("button", name="Not here, move to end").click()
    expect(ana.get_by_role("heading", name="1 person ahead of you")).to_be_visible()
    dee.get_by_role("button", name="Call next student").click()
    dee.get_by_role("button", name="Done, call next").click()
    expect(ben.get_by_text("You’ve been helped.")).to_be_visible()
    expect(ana.get_by_role("heading", name="Your turn. Dee is ready for you.")).to_be_visible()


def test_a_second_helper_and_the_staff_link(person, queue, servers):
    queue.join("Ana")
    queue.join("Ben")
    links = [person(f"{servers[n]}/#/{queue.code}/staff/{queue.key}") for n in (0, 1)]
    for page, name in zip(links, ("Dee", "Eve")):
        start_helping(page, name)
        assert queue.key not in page.url
        page.get_by_role("button", name="Call next student").click()
    expect(links[0].get_by_role("heading", name="Ana")).to_be_visible()
    expect(links[1].get_by_role("heading", name="Ben")).to_be_visible()
    expect(links[0].get_by_text("with Eve", exact=True)).to_be_visible()

    links[0].get_by_role("button", name="Stop new students joining").click()
    late = person(f"{servers[0]}/#/{queue.code}")
    expect(late.get_by_text("This queue is closed")).to_be_visible()


def test_trying_it_alone(person, servers):
    page = person(servers[0])
    page.get_by_role("button", name="Try it with sample students").click()
    expect(page.get_by_role("heading", name="3 waiting")).to_be_visible()
    with page.context.expect_page() as opened:
        page.get_by_role("link", name="Open the student page").click()
    student = opened.value
    join(student, "Me")
    expect(student.get_by_role("heading", name="3 people ahead of you")).to_be_visible()
    expect(page.get_by_role("heading", name="4 waiting")).to_be_visible()
    page.get_by_role("button", name="Call next student").click()
    for _ in range(3):
        page.get_by_role("button", name="Done, call next").click()
        page.wait_for_timeout(200)
    expect(student.get_by_role("heading", name="Your turn. Demo TA is ready for you.")).to_be_visible()


def test_wrong_links(person, queue, servers):
    expect(person(f"{servers[0]}/#/NOPE").get_by_role("heading", name="No queue called NOPE")).to_be_visible()
    for link in (f"{queue.code}/staff/wrong", f"{queue.code}/staff"):
        page = person(f"{servers[0]}/#/{link}")
        expect(page.get_by_role("heading", name="This staff link doesn’t work")).to_be_visible()


def test_the_server_goes_away_and_comes_back(person, queue):
    port = free_port()

    def serve():
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server.main:app", "--port", str(port), "--log-level", "error"], cwd=ROOT
        )
        httpx.Client(transport=httpx.HTTPTransport(retries=8)).get(f"http://127.0.0.1:{port}/api/queues/NOPE")
        return process

    process = serve()
    try:
        page = person(f"http://127.0.0.1:{port}/#/{queue.code}")
        join(page, "Ana")
        expect(page.get_by_role("heading", name="You’re next")).to_be_visible()
        process.kill()
        process.wait()
        expect(page.get_by_text("Connection lost.")).to_be_visible()
        # Called while this screen couldn't hear about it.
        queue.next("Dee")
        process = serve()
        expect(page.get_by_role("heading", name="Your turn. Dee is ready for you.")).to_be_visible(timeout=20_000)
        expect(page.get_by_text("Connection lost.")).to_be_hidden()
    finally:
        process.kill()
        process.wait()


def test_fits_a_small_phone(person, queue, servers):
    token_page = person(f"{servers[0]}/#/{queue.code}", viewport={"width": 320, "height": 640})
    staff = person(f"{servers[0]}/#/{queue.code}/staff/{queue.key}", viewport={"width": 320, "height": 640})
    start_helping(staff, "Dee")
    queue.join("W" * 60, "topic" * 40)
    join(token_page, "Ana")
    expect(token_page.get_by_role("heading", name="1 person ahead of you")).to_be_visible()
    for page in (token_page, staff):
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
