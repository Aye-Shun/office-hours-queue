def test_first_come_first_served(queue):
    tokens = [queue.join(name) for name in ("Ana", "Ben", "Cy")]
    assert queue.line() == ["Ana", "Ben", "Cy"]
    assert [queue.mine(t)["ahead"] for t in tokens] == [0, 1, 2]

    first = queue.next("Dee").json()["called"]
    assert queue.line("helping") == ["Ana"]
    assert queue.mine(tokens[0]) == {"state": "helping", "helper": "Dee"}
    assert queue.mine(tokens[2])["ahead"] == 1

    queue.next("Dee", finishing=first)
    assert queue.mine(tokens[0])["state"] == "done"
    assert queue.line("helping") == ["Ben"]


def test_nobody_waiting(queue):
    assert queue.next("Dee").json() == {"called": None}
    queue.join("Ana")
    ana = queue.next("Dee").json()["called"]
    # Next still finishes the last student.
    assert queue.next("Dee", finishing=ana).json() == {"called": None}
    assert queue.staff()["helping"] == 0


def test_joining_twice_keeps_one_place(queue):
    token = queue.join("Ana")
    queue.join("Ben")
    queue.join("Ana again", token=token)
    assert queue.line() == ["Ana", "Ben"]


def test_can_join_again_after_being_helped(queue):
    token = queue.join("Ana")
    ana = queue.next("Dee").json()["called"]
    queue.act(ana, "done")
    queue.join("Ana", "one more thing", token=token)
    assert queue.mine(token)["state"] == "waiting"


def test_leaving(queue):
    ana, ben = queue.join("Ana"), queue.join("Ben")
    assert queue.leave(ana).status_code == 204
    assert queue.mine(ana)["state"] == "left"
    assert queue.mine(ben)["ahead"] == 0
    # Someone who has been called stays with their helper.
    queue.next("Dee")
    queue.leave(ben)
    assert queue.line("helping") == ["Ben"]


def test_not_here_goes_to_the_end(queue):
    ana, _ = queue.join("Ana"), queue.join("Ben")
    ticket = queue.next("Dee").json()["called"]
    assert queue.act(ticket, "not-here").status_code == 204
    assert queue.line() == ["Ben", "Ana"]
    assert queue.mine(ana)["ahead"] == 1
    # Both buttons are for a student who is being helped.
    assert queue.act(ticket, "not-here").status_code == 409
    assert queue.act(ticket, "done").status_code == 409


def test_a_second_click_on_next_does_not_skip_a_student(queue):
    queue.join("Ana")
    queue.join("Ben")
    assert queue.next("Dee").status_code == 200
    # The second click was sent by a screen that still showed nobody.
    assert queue.next("Dee").status_code == 409
    assert queue.line("helping") == ["Ana"]
    assert queue.line() == ["Ben"]


def test_closed_queue(queue):
    token = queue.join("Ana")
    queue.set_open(False)
    reply = queue.http.post(
        f"{queue.path}/tickets", json={"student": "Late"}, headers={"X-Ticket-Token": "x" * 22}
    )
    assert (reply.status_code, reply.json()["detail"]) == (409, "This queue is closed.")
    # Those already in line stay in it.
    assert queue.mine(token)["state"] == "waiting"
    assert queue.next("Dee").json()["called"]


def test_students_only_see_themselves(queue):
    ana = queue.join("Ana", "midterm grade")
    queue.join("Ben", "recursion")
    queue.next("Dee")
    for headers in ({}, {"X-Ticket-Token": ana}):
        seen = queue.http.get(queue.path, headers=headers).text
        for private in ("Ben", "recursion", "midterm", "tickets", "key"):
            assert private not in seen


def test_staff_link_is_needed(queue):
    queue.join("Ana")
    for headers in ({}, {"X-Staff-Key": "wrong"}, {"X-Staff-Key": queue.key[:-1]}):
        for method, path, body in (
            ("POST", "/next", {"helper": "Dee"}),
            ("POST", "/tickets/1/done", None),
            ("POST", "/tickets/1/not-here", None),
            ("PATCH", "", {"open": False}),
            ("DELETE", "", None),
        ):
            assert queue.http.request(method, queue.path + path, json=body, headers=headers).status_code == 403
    assert queue.http.get(queue.path, headers={"X-Staff-Key": "wrong"}).status_code == 403


def test_one_queues_key_does_not_work_on_another(queue, servers):
    from conftest import Queue

    other = Queue(servers[0])
    other.join("Ana")
    ana = other.next("Dee").json()["called"]
    assert queue.act(ana, "done").status_code == 409
    assert queue.http.post(f"{other.path}/next", json={"helper": "Eve"}, headers=queue.staff_headers).status_code == 403
    assert other.line("helping") == ["Ana"]


def test_bad_input(queue):
    headers = {"X-Ticket-Token": "x" * 22}
    for body in ({"student": "  "}, {"student": "a" * 61}, {"student": "Ana", "topic": "a" * 201}, {}):
        assert queue.http.post(f"{queue.path}/tickets", json=body, headers=headers).status_code == 422
    assert queue.http.post(f"{queue.path}/tickets", json={"student": "Ana"}).status_code == 422
    assert queue.http.get("/api/queues/NOPE").status_code == 404
    assert queue.http.get(queue.path.lower()).status_code == 200

