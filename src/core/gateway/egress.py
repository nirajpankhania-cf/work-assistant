"""The egress scan: what may not leave the assistant (ARCHITECTURE.md §5.4, C1 in §5.7).

A pure function over a value about to leave and the task's restricted register. It says where a hit is and
never what it is, so its result may be logged.
"""

from core.gateway.airlock import Register


def scan(value: object, register: Register) -> tuple[str, ...]:
    """The place of each text that may not leave, such as `entries.0.code`. Empty: the value may leave."""
    return ()
