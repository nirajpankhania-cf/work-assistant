"""What the employee's words refer to, as far as code can tell without a model (ARCHITECTURE.md §4.2 step 3).

A whole name or title, or words that only one project's name holds, and never a guess.
What code cannot match goes to M6.
"""

import re
from collections.abc import Iterable

from core.contracts import Id
from core.records import Project


def named_project(words: str, projects: Iterable[Project]) -> Id | None:
    """The one project whose name or alias stands whole in the words. None: no name does, or several do."""
    said = words.casefold()
    names = {(name.casefold(), each.project_id) for each in projects for name in (each.name, *each.aliases)}
    held = {(name, project_id) for name, project_id in names if _stands_in(name, said)}
    # A name inside a longer name that the words also hold was not said on its own.
    said_alone = {
        project_id
        for name, project_id in held
        if not any(name != longer and _stands_in(name, longer) for longer, _ in held)
    }
    return said_alone.pop() if len(said_alone) == 1 else None


def shortened_project(words: str, projects: Iterable[Project], clients: Iterable[str]) -> Id | None:
    """The one project with a name or alias that holds these words in a row. None: no project, or several.

    One word is too little to go on. Words inside a client's name may mean any project for that client.
    """
    said = " ".join(words.casefold().split())
    if len(said.split()) < 2 or any(_stands_in(said, client.casefold()) for client in clients):
        return None
    fits = {
        each.project_id
        for each in projects
        if any(_stands_in(said, name.casefold()) for name in (each.name, *each.aliases))
    }
    return fits.pop() if len(fits) == 1 else None


# Work before, after or in place of a session names it too. Whether it is the session is then for M6.
_AROUND_IT = re.compile(
    r"\b(?:prep\w*|follow(?:ing|ed)?[- ]?up|in place of|instead of|replac\w*|before|after|ahead of)\b",
    re.IGNORECASE,
)


def names_entry(words: str, title: str) -> bool:
    """The whole title stands in the words, as the session itself. A title of one word, such as "Review", is
    also a common word, so it must keep its capitals."""
    if _AROUND_IT.search(re.sub(re.escape(title), "", words, flags=re.IGNORECASE)):
        return False
    if len(title.split()) > 1:
        words, title = words.casefold(), title.casefold()
    return _stands_in(title, words)


def _stands_in(name: str, words: str) -> bool:
    return bool(name.strip()) and re.search(rf"(?<!\w){re.escape(name.strip())}(?!\w)", words) is not None


# M7, by code. No model reads the titles: an entry that no note covers is asked about either way, so a hold
# that is missed here changes only the wording, unless a note also seems to cover it.
_MARKS_A_HOLD = re.compile(
    r"\b(?:hold|on hold|placeholder|tbc|tbd|to be (?:confirmed|decided|determined)|tentative|provisional"
    r"|save the date)\b",
    re.IGNORECASE,
)
_IS_ONLY_A_HOLD = re.compile(
    r"(?:block(?:ed)?(?: (?:out|time))?|busy|reserved|unavailable|do not book|(?:focus|prep) time|n/?a|\W*)",
    re.IGNORECASE,
)


def is_hold(title: str) -> bool:
    """The policy says a hold or placeholder always needs the employee (C4)."""
    return bool(_MARKS_A_HOLD.search(title) or _IS_ONLY_A_HOLD.fullmatch(title.strip()))
