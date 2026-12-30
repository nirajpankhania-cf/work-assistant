"""Which served policies a request outside the pilot names (D-76). None, unless every step is certain.

A word that a request shares with a policy proves little: "Can you monitor my inbox?" asks for no monitor. So
the request must be one plain ask whose every word is understood, as M8 is read (policy.py). No policy ID and
no subject is written here. Both come from the served policies.
"""

import re
from collections.abc import Mapping, Set
from dataclasses import dataclass
from datetime import date
from itertools import takewhile

from core.contracts import Id
from core.graph.build import policy_headers

# ---------- the policies ----------
# The whole sentence. "Out of scope for contractors" and "Repairs are out of scope" say something else.
_SCOPE = re.compile(
    r"(?:(?:this policy|it) is )?(?:out of scope|out-of-scope|not in scope|outside (?:the )?scope)"
    r"(?: (?:for|of) (?:the|this) (?:work )?(?:assistant(?: pilot)?|pilot))?\.?",
    re.IGNORECASE,
)
_EVERY_REQUEST = re.compile(
    r"applies to (?:every|all|any|each) requests?"
    r"(?: (?:that )?the (?:work )?assistant (?:handles|receives)(?: for (?:an employee|employees))?)?\.?",
    re.IGNORECASE,
)
# Where a sentence stops naming its subject and starts to say what happens to it.
_SUBJECT_ENDS = re.compile(
    r"\b(?:is|are|was|were|has|have|do|does|can|cannot|may|must|should|shall|will|need|needs|go|goes|not|to"
    r"|through|with|in|by|via|from|at|on|under|before|after)\b",
    re.IGNORECASE,
)
_SMALL_WORDS = frozenset(("a", "an", "the", "all", "any", "each", "every", "our", "your", "for", "of"))


@dataclass(frozen=True, slots=True)
class _Policy:
    title: str
    header: tuple[str, ...]  # the sentences under the title
    sentences: tuple[str, ...]  # of the text under those


def _sentences(text: str) -> tuple[str, ...]:
    return tuple(each for each in re.split(r"(?<=\.)\s+", " ".join(text.split())) if each)


def _parsed(policy_id: Id, text: str) -> _Policy:
    first, *lines = text.splitlines() or [""]
    under = list(takewhile(str.strip, lines))
    rest = re.sub(r"(?m)^\d+\.\s+", "", "\n".join(lines[len(under) :]))
    return _Policy(first.replace(policy_id, "").lstrip("# "), _sentences("\n".join(under)), _sentences(rest))


def _without_scope(policy_id: Id, policy: _Policy) -> str:
    """The policy as it would stand if it were in scope. Its header is then judged as any other (D-43)."""
    kept = " ".join(each for each in policy.header if not _SCOPE.fullmatch(each))
    return f"# {policy_id} {policy.title}\n{kept}\n"


# A text that says one of these may take something back, so its policy is not used.
_DOUBT = re.compile(
    r"\b(?:except\w*|exempt\w*|exclud\w*|other than|apart from|unless|until|however|but|only|in scope|instead"
    r"|withdrawn|superseded|replaced|expired|ended|no longer|can now)\b",
    re.IGNORECASE,
)


def _is_plain(policy: _Policy) -> bool:
    """It says nothing that takes its header back, and names the assistant only for what it does not do."""
    said = (policy.title, *policy.sentences)
    helps = (each for each in policy.sentences if re.search(r"\bassistant\b", each, re.IGNORECASE))
    refuses = all(re.search(r"\b(?:does not|cannot|never|will not)\b", each) for each in helps)
    return refuses and not any(map(_DOUBT.search, said))


def _one(word: str) -> str:
    """The word for one thing: "laptops" and "laptop" are the same."""
    return word.lower().removesuffix("s")


def _words(text: str) -> list[str]:
    return [_one(word) for word in re.findall(r"[^\W\d_]+", text)]


@dataclass(frozen=True, slots=True)
class _Subject:
    title: frozenset[str]  # each names a thing by itself: "expense", of "Expense claims"
    text: frozenset[str]  # the same, from what the sentences are about
    beside: frozenset[str]  # what may follow a name: "claim"


def _subject(policy: _Policy, elsewhere: Set[str]) -> _Subject:
    title, text, beside = set[str](), set[str](), set[str]()
    for names, about in ((title, policy.title), *((text, each) for each in policy.sentences)):
        for thing in re.split(r",|\band\b|\bor\b", _SUBJECT_ENDS.split(about)[0]):
            words = [word for word in _words(thing) if word not in _SMALL_WORDS]
            if own := [word for word in words if word not in elsewhere]:
                names.add(own[0])
                beside |= set(own[1:])
    return _Subject(frozenset(title), frozenset(text), frozenset(beside))


# ---------- the request ----------
# The forms of an ask, each matched from the first word to the last, as the values of M8 are (policy.py).
_POLITE = r"(?:(?:hi|hello|please),? )*"
_CAN = f"{_POLITE}(?:(?:(?:can|could|would) you|(?:can|could) i) (?:please )?)?"
_WANT = f"{_POLITE}i(?: (?:need|want|would like)|'d like)"
_GET = "(?:order|get|buy|book|request)"
_FILE = "(?:file|submit|make|raise|claim)"
_SOME = "(?:(?:a|an|some|another|new|second|bigger|replacement|one|two|three|[1-9]) )*"
_END = r"(?: for me)?(?:,? (?:please|thanks|thank you))?"
# What a claim is for. Only the words beside the occasion, and one place, are not known: "the Boston trip".
_OCCASION = (
    "(?:trip|visit|travel|flight|train|taxi|hotel|meeting|conference|dinner|lunch|breakfast|day|week|month"
    "|january|february|march|april|may|june|july|august|september|october|november|december)s?"
)
_WHICH = "(?:(?:the|a|an|my|our|last|this) )"
_OPEN = rf"(?!(?:no|not|never|and|or|your|his|her|their|{_OCCASION})\b)[\w-]+ "
_DETAIL = (
    f"(?: (?:for|from) (?:{_WHICH}(?:{_OPEN}){{0,2}}|(?:{_OPEN})?){_OCCASION}"
    r"(?: (?:in|to|of) [\w-]+)?(?: (?:last|this) (?:week|month))?)?"
)


def _any(words: Set[str]) -> str:
    return f"(?:{'|'.join(sorted(words))})s?"


def _asks_for(request: str, subject: _Subject) -> bool:
    """Whether the request is one plain ask for this subject, understood from end to end."""
    said = re.sub(" +", " ", request.lower().replace("\u2019", "'").strip().rstrip(".!? "))
    file = f"(?:{_CAN}|{_WANT} to ){_FILE} (?:(?:my|a|an) )?"
    if subject.beside:  # its policy has a word for what is filed, such as the claim of "expense claims"
        claim = f"{file}{_any(subject.title)}(?: {_any(subject.beside)})?"
        return re.fullmatch(f"{claim}{_DETAIL}{_END}", said) is not None
    # A thing to be given. No detail: "a monitor for our website" is another thing of that name.
    name = _any(subject.title | subject.text)
    things = f"{_SOME}{name}(?:(?:,|,? and) {_SOME}{name})*"
    get = f"(?:{_CAN}{_GET}(?: me)?|{_WANT}(?: to {_GET}(?: me)?)?) {things}"
    return re.fullmatch(f"(?:{get}|{file}{name} requests?){_END}", said) is not None


def policies_outside(request: str, texts: Mapping[Id, str], on: date) -> tuple[Id, ...]:
    """The policies for every request, and the one that rules this one out. None if either is not certain."""
    policies = {policy_id: _parsed(policy_id, text) for policy_id, text in texts.items()}
    headers = policy_headers({i: _without_scope(i, policy) for i, policy in policies.items()}, on)
    in_force = {i for i, header in headers.items() if header.status == "in_force"}
    scoped = {i for i in in_force if any(map(_SCOPE.fullmatch, policies[i].header))}
    general = {i for i in in_force - scoped if any(map(_EVERY_REQUEST.fullmatch, policies[i].header))}
    outside = {i for i in scoped if _is_plain(policies[i])}
    # A word means what it means in every policy that may hold now. One that has ended says nothing of it.
    others = {i for i, header in headers.items() if header.status in ("in_force", "unknown")} - outside
    elsewhere = {word for i in others for word in _words(texts[i])}
    subjects = {i: _subject(policies[i], elsewhere) for i in outside}
    said = set(_words(request))
    named = [i for i, subject in subjects.items() if (subject.title | subject.text) & said]
    if len(named) != 1 or not general or not _asks_for(request, subjects[named[0]]):
        return ()
    return tuple(sorted((*general, *named)))
