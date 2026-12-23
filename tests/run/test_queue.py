"""Which rows of the queue can be worked, and in which order."""

from core.run import queue

ROW = {"task_id": "T-1", "employee_id": "E-1", "received_at": "2031-03-07T09:00:00Z", "utterance": "Hello"}


# ---------- usable ----------
def test_usable_row_without_a_task_id_is_counted_and_left_out() -> None:
    rows = [ROW, {**ROW, "task_id": None}, "not a row"]

    assert queue.usable({"tasks": rows}) == ((ROW,), 2)


def test_usable_second_row_with_one_task_id_is_left_out() -> None:
    # The assessors' checker refuses a file that names a task twice.
    assert queue.usable({"tasks": [ROW, {**ROW, "utterance": "Again"}]}) == ((ROW,), 1)


# ---------- by_time ----------
def test_by_time_later_request_first_in_the_queue_is_worked_second() -> None:
    late, early = (
        {**ROW, "received_at": "2031-03-07T09:30:00Z"},
        {**ROW, "received_at": "2031-03-07T10:00:00+01:00"},
    )

    assert queue.by_time([late, early]) == [early, late]


def test_by_time_request_with_no_readable_time_is_worked_last() -> None:
    unreadable, no_zone = {**ROW, "received_at": "soon"}, {**ROW, "received_at": "2031-03-07T09:00:00"}

    assert queue.by_time([unreadable, no_zone, ROW]) == [no_zone, ROW, unreadable]
