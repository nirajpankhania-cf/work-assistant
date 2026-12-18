"""Where a text holds a password, a code or a token (ARCHITECTURE.md §5.4).

Patterns only, so a secret in a form nobody thought of is missed. Three signs are used: a word that introduces
a secret, a login inside a URL, and a value that looks random. Matching runs on a folded copy of the text, so a
look-alike letter or an invisible character changes nothing. The spans are positions in the text as given.
"""

import re
import unicodedata
from collections.abc import Iterator

Span = tuple[int, int]

_LOOKALIKES = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u0501\u043e\u03b1\u03bf\u03bd\u03b9\u03ba",
    "aeopcyxijsdoaovik",
)
_PASSWORD = (
    r"pass[\s_-]?(?:word|phrase|key)s?|passwd|passwort|kennwort|pwd|pswd|pword|p/w|pw|psw|credentials?|creds"
    r"|(?:recovery|seed|secret|memorable|security)[\s_-](?:phrase|word|answer)"
    r"|(?:client|shared|app)[\s_-]secrets?"
    r"|(?:api|access|secret|private|recovery|security|encryption|licen[cs]e|activation|wi-?fi|network)[\s_-]?keys?"
    r"|(?:(?:access|auth|bearer|session|refresh|login)[\s_-])?tokens?"
    r"|(?:vpn|wi-?fi|login|log-in|admin|guest)[\s_-]pass|pass(?=\s*[:=])|secret(?=\s*[:=])"
)
_CODE = (
    r"pass[\s_-]?codes?|pin(?:[\s_-](?:code|number))?|otp|totp"
    r"|(?:lock|locker|safe|door|padlock)\s+combination|voicemail(?=\s+\d{4}\b)"
    r"|(?:one[\s-]time|single[\s-]use)[\s_-](?:pass)?(?:code|word)s?"
    r"|(?:verification|security|access|login|log-in|sign-in|door|gate|entry|alarm|backup|recovery|unlock|safe"
    r"|lock|locker|badge|alarm|sms|text|two-step|mfa|2fa|two-factor|auth(?:entication|enticator)?|entrance|building)[\s_-]codes?"
)
_ORDINARY_CODE = (
    r"charge|cost|project|booking|area|zip|postal|post|country|dialling|error|status|job|billing|work|expense"
)
_WORD = re.compile(rf"(?<![^\W_])(?:(?P<code>{_CODE})|(?P<password>{_PASSWORD}))(?![^\W_])", re.I)
_ANY_CODE = re.compile(
    rf"(?<![^\W_])(?<!-)(?:(?P<ordinary>{_ORDINARY_CODE})[\s_-])?(?:code|authenticator)(?![^\W_])", re.I
)
_LONG_NUMBER = re.compile(
    r"(?:\b(?:is|was|showed|said|reads|sent)|[:=])\s+([*#]?(?:\d{3}[ -]\d{3}|\d{4,8})[*#]?)(?![\w-])", re.I
)
_NETWORK_KEY = re.compile(r"\b(?:wi-?fi|network|router|hotspot)\b[^.!?\n]{0,40}\bkey\s+(?:is\s+)?(\S+)", re.I)
_TYPED = re.compile(
    r"\b(?:typed?|enter(?:ed)?|unlock(?:s|ed)?(?:\s+\w+){0,3}\s+with|gets?\s+(?:me|you|us)?\s*in\s+with)\s+(\S+)",
    re.I,
)
_URL = re.compile(r"\w+://\S+")
_LONG_PART = re.compile(r"[A-Za-z0-9_]{20,}")
_SHORT_CODE = re.compile(
    r"(?<![\w-])[*#]?(?:\d{3,10}|(?=[A-Z]*\d)[A-Z0-9]{4,12}(?:-[A-Z0-9]{4,12})*)[*#]?(?![\w-]|[:.]\d)"
)
_LATER_COLON = re.compile(r"[^.!?\n:=]{0,40}[:=]\s*")
_QUOTED_BEFORE = re.compile(
    r"""["`\u201c]([^"`\u201c\u201d\n]{3,80})["`\u201d]\s+(?:is|was|as|for)\s+(?:\w+\s+){0,3}$""", re.I
)
_PLAIN_BEFORE = re.compile(r"(?:^|[.!?:,]\s+)(\S+)\s+(?:is|was)\s+(?:my|the|our)\s+$", re.I)
_LOG_IN = re.compile(r"\b(?:log|sign)(?:ged)?[\s-]?(?:in|on)\s+(?:with|as|using)\b", re.I)
_SENTENCE_END = re.compile(r"[.!?]+(?:\s|$)|\n\s*\n")
_LINK = re.compile(
    r"\s*(?:\([^)\n]{0,40}\)\s*)?(?:(?:for|to|on|at|in)\s+(?:[\w-]+\s+){1,4}?)?(?:(?:is|was|are)(?:\s+(?:now|still|currently))?\b\s*[:=]?|[:=]|->)\s*",
    re.I,
)
_QUOTED = re.compile(
    r"""[^\n"'`\u201c\u2018\u00ab]{0,40}(?:"([^"\n]{3,80})"|`([^`\n]{3,80})`|\u201c([^\u201d\n]{3,80})\u201d|\u00ab([^\u00bb\n]{3,80})\u00bb|(?<!\w)'([^'\n]{3,80})'|\u2018([^\u2019\n]{3,80})\u2019)"""
)
_CHANGED_TO = re.compile(
    r"\b(?:chang|set|reset|updat|switch)\w*\s+(?:\w+\s+){0,3}?(?:password|passphrase|pwd)\s+to\s+(\S+)", re.I
)
_DIGIT_GROUPS = re.compile(r"(?<![\w-])\d{2,4}(?:[ -]\d{2,4}){1,3}(?![\w-])")
_BEFORE = re.compile(
    r"(\S+)\s+(?:(?:is|was|as|for)\s+(?:(?:my|the|our|your|a)\s+)?(?:[\w-]+\s+){0,2}|\(\s*)$", re.I
)
_URL_LOGIN = re.compile(r"://[^\s/:@]*:([^\s/@]+)@")
_FIELD = re.compile(
    r"(?:password|passwd|passcode|pwd|pass|\bpw|token|key|secret|\bsig|signature|\bauth|\botp|\bpin)=([^\s&;\"']+)",
    re.I,
)
_TOKEN = re.compile(r"\S+")
_NOT_A_VALUE = frozenset(
    [
        "a",
        "about",
        "again",
        "all",
        "already",
        "also",
        "always",
        "an",
        "and",
        "any",
        "at",
        "being",
        "broken",
        "but",
        "by",
        "correct",
        "different",
        "due",
        "empty",
        "fine",
        "for",
        "from",
        "gone",
        "good",
        "here",
        "how",
        "i",
        "in",
        "incorrect",
        "invalid",
        "it",
        "its",
        "just",
        "kept",
        "lost",
        "me",
        "missing",
        "my",
        "needed",
        "never",
        "no",
        "not",
        "now",
        "of",
        "off",
        "ok",
        "old",
        "on",
        "only",
        "or",
        "our",
        "out",
        "please",
        "required",
        "reset",
        "same",
        "so",
        "still",
        "stored",
        "strong",
        "sent",
        "shared",
        "set",
        "somewhere",
        "that",
        "the",
        "their",
        "then",
        "there",
        "this",
        "to",
        "too",
        "unknown",
        "until",
        "up",
        "valid",
        "very",
        "weak",
        "what",
        "when",
        "where",
        "which",
        "with",
        "within",
        "without",
        "working",
        "wrong",
        "you",
        "your",
        "unchanged",
        "secure",
        "safe",
    ]
)
_PLAIN = re.compile(  # what ordinary work text is full of
    r"[A-Z]{1,6}(?:-[A-Z]{1,6})*-[A-Z]{0,3}\d{1,8}"  # a charge code or a record ID
    r"|[A-Z]{2}\d{2,4}|\d{1,3}[A-Z]"  # a flight, a seat
    r"|\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z?)?|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{1,2}[A-Za-z]{3}\d{2,4}"  # a date
    r"|\d{1,2}:\d{2}(?:-\d{1,2}:\d{2})?|[\d.]+(?:h|hrs?|hours?|m|mins?|minutes?|d|days?|%|x|k)(?:\d{1,2}m?)?"
    r"|[$\u20ac\u00a3]?[\d,]+(?:\.\d+)?|(?:USD|EUR|GBP)\d+|v?\d+(?:\.\d+)+"  # an amount, a version
    r"|[^\s@]+@[^\s@]+\.[A-Za-z]+|\w+://\S+|[\w.-]+\.[A-Za-z]{2,5}"  # an address, a URL, a file
)


def secret_spans(text: str) -> list[Span]:
    """Sorted and apart. Each covers one value and none of the words around it."""
    folded, origin = _fold(text)
    found = sorted((origin[start], origin[end - 1] + 1) for start, end in _spans(folded) if start < end)
    apart: list[Span] = []
    for start, end in found:
        if apart and start <= apart[-1][1]:
            apart[-1] = (apart[-1][0], max(end, apart[-1][1]))
        else:
            apart.append((start, end))
    return apart


def _fold(text: str) -> tuple[str, list[int]]:
    """The text in plain letters without invisible characters, and where each character came from."""
    folded, origin = [], []
    for index, char in enumerate(text):
        if unicodedata.category(char) == "Cf":
            continue
        plain = unicodedata.normalize("NFKC", char)
        folded.append((plain if len(plain) == 1 else char).translate(_LOOKALIKES))
        origin.append(index)
    return "".join(folded), origin


def _spans(text: str) -> Iterator[Span]:
    for pattern in (_URL_LOGIN, _FIELD):
        yield from (found.span(1) for found in pattern.finditer(text))
    for pattern in (_CHANGED_TO, _NETWORK_KEY):
        for found in pattern.finditer(text):
            yield from _plain_word(text, *found.span(1))
    for found in _TYPED.finditer(text):
        yield from _odd(text, *found.span(1))
    urls = [url.span() for url in _URL.finditer(text)]
    for found in _WORD.finditer(text):
        if not any(start <= found.start() < end for start, end in urls):  # a page about passwords
            yield from _introduced(text, found.end(), is_code=found["code"] is not None)
            yield from _named_after(text, found.start())
    for found in _LOG_IN.finditer(text):
        yield from _odd_values(text, found.end())
    for found in _ANY_CODE.finditer(text):
        if not found["ordinary"] and (
            number := _LONG_NUMBER.search(text, found.end(), _sentence_end(text, found.end()))
        ):
            yield number.span(1)
    for start, end in urls:
        yield from (part.span() for part in _LONG_PART.finditer(text, start, end) if _looks_random(part[0]))
    for token in _TOKEN.finditer(text):
        start, end = _trim(text, *token.span())
        if _looks_random(text[start:end]):
            yield start, end


def _introduced(text: str, at: int, *, is_code: bool) -> Iterator[Span]:
    """What follows a word such as "password"."""
    end = _sentence_end(text, at)
    if quoted := _QUOTED.match(text, at, end):
        yield quoted.span(quoted.lastindex or 0)
    elif is_code:
        yield from _code_value(text, at, end)
    else:
        link = _LINK.match(text, at)
        colon = _LATER_COLON.match(text, at, end)
        phrase = _phrase(text, link.end() if link else colon.end() if colon else end)
        if phrase:
            yield phrase
            return
        if link and (value := _TOKEN.match(text, link.end())):
            yield from _plain_word(text, *value.span())
        yield from _odd_values(text, at)


def _code_value(text: str, at: int, end: int) -> Iterator[Span]:
    """The first number, or short run of capitals and digits."""
    end = min(end, at + 70)
    for pattern in (_DIGIT_GROUPS, _SHORT_CODE):
        if found := pattern.search(text, at, end):
            yield found.span()
            return
    yield from _odd_values(text, at)


def _phrase(text: str, at: int) -> Span | None:
    """Four or more plain words to the end of the sentence, with none that a sentence about a password has."""
    end = _sentence_end(text, at)
    words = text[at:end].split()
    plain = all(word.isalpha() and word.lower() not in _NOT_A_VALUE for word in words)
    return (at, at + len(text[at:end].rstrip(" .!?\n"))) if 2 < len(words) < 13 and plain else None


def _plain_word(text: str, start: int, end: int) -> Iterator[Span]:
    start, end = _trim(text, start, end)
    word = text[start:end]
    if len(word) > 2 and word.lower() not in _NOT_A_VALUE and not re.fullmatch(r"[A-Za-z]+(?:ed|ing)", word):
        yield start, end


def _odd_values(text: str, at: int) -> Iterator[Span]:
    """Every value in the rest of the sentence that is not an ordinary word, date or ID."""
    for token in _TOKEN.finditer(text, at, min(_sentence_end(text, at), at + 70)):
        yield from _odd(text, token.start(), _token_end(text, token.start()))


def _odd(text: str, start: int, end: int) -> Iterator[Span]:
    start, end = _trim(text, start, end)
    if _is_odd(text[start:end]):
        yield start, end


def _named_after(text: str, at: int) -> Iterator[Span]:
    """The value in "X is my password"."""
    since = max(0, at - 110)
    if quoted := _QUOTED_BEFORE.search(text, since, at):
        yield quoted.span(1)
    if plain := _PLAIN_BEFORE.search(text, since, at):
        yield from _plain_word(text, *plain.span(1))
    if before := _BEFORE.search(text, since, at):
        start, end = _trim(text, *before.span(1))
        if _is_odd(text[start:end]) or re.fullmatch(r"\d{4,10}", text[start:end]):
            yield start, end


def _is_odd(value: str) -> bool:
    has_digit = any(char.isdigit() for char in value)
    has_letter = any(char.isalpha() for char in value)
    has_symbol = re.search(r"\w[#$%^&*!?@~+=_]+\w", value) is not None
    return len(value) > 4 and has_letter and (has_digit or has_symbol) and _PLAIN.fullmatch(value) is None


def _looks_random(value: str) -> bool:
    """With no word beside it, only a value nobody writes by accident."""
    if len(value) < 8 or _PLAIN.fullmatch(value) or "/" in value or not any(char.isdigit() for char in value):
        return False
    if len(value) >= 16 and re.fullmatch(r"[\w+=-]+", value) and len(re.findall(r"\d", value)) > 2:
        return re.search(r"[A-Za-z]", value) is not None and value.count("-") < 2 and value.count("_") < 2
    mixed = re.search(r"[a-z]", value) and re.search(r"[A-Z]", value)
    inside = re.search(r"[A-Za-z]\d+[A-Za-z]", value) or re.search(r"[#$%^&*!?@~]", value)
    return bool(mixed and inside) or re.search(r"\w[#$%^&*!~]\w", value) is not None


def _sentence_end(text: str, at: int) -> int:
    end = _SENTENCE_END.search(text, at)
    return end.start() if end else len(text)


def _token_end(text: str, start: int) -> int:
    token = _TOKEN.match(text, start)
    return token.end() if token else start


def _trim(text: str, start: int, end: int) -> Span:
    """Without the punctuation around it. A closing ! or ? stays in: it is often part of a password."""
    while start < end and text[start] in "([{<\"'`\u201c\u2018\u00ab,;:":
        start += 1
    while start < end and (text[end - 1] in ".,;:>\"'`\u201d\u2019\u00bb" or _is_unopened(text[start:end])):
        end -= 1
    return start, end


def _is_unopened(value: str) -> bool:
    return any(value[-1] == close and opened not in value for opened, close in ("()", "[]", "{}"))
