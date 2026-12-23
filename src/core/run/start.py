"""What a run reads and checks once, before its first request (ARCHITECTURE.md §7.2, §8.3).

A failure of the service, of every reader or of the state folder stops the run here, while nothing has been
asked, confirmed or written. Everything else has a fallback, and is only a warning.
"""

from datetime import date

from core.ports.service import ServiceRead, ServiceReader


def day_of_the_run(router: ServiceReader) -> date:
    """The day the service works for, which is not the day on this machine's clock."""
    return date.fromisoformat(str(router.read(ServiceRead(route="/health")).get("as_of")))
