r"""Where a text holds a password, a code or a token (ARCHITECTURE.md §5.4).

Patterns only, so a secret in a form nobody thought of is missed. Four signs are used: a word that names a
secret, a verb that introduces one, a login or a field inside a URL or a connection string, and a value that
looks random or like a made-up word with digits.

Matching runs on a folded copy of the text, so a look-alike letter or an invisible character changes nothing.
The spans are positions in the text as given. Quote marks outside ASCII are written as \u escapes.
"""

import re
import unicodedata
from collections.abc import Iterator

Span = tuple[int, int]

# Cyrillic and Greek letters that look Latin. NFKC already folds the full-width ones.
_LOOKALIKES = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u0501\u043a\u03b1\u03bf\u03bd\u03b9\u03ba",
    "aeopcyxijsdkaovik",
)

# ---------- words that name a secret ----------
_PASSWORD = (
    r"pass[\s_-]?(?:word|phrase|key)s?|passwd|pwd|pswd|pword|p/w|pw|psw|credentials?|creds"
    r"|passwort|kennwort|contrase.a|mot\s+de\s+passe|senha|wachtwoord"
    r"|(?:recovery|seed|secret|memorable|security)[\s_-](?:phrase|words?|answer)"
    r"|(?:client|shared|app)[\s_-]secrets?"
    r"|(?:api|access|secret|private|recovery|security|encryption|licen[cs]e|activation|wi-?fi|network)"
    r"[\s_-]?keys?"
    r"|(?:(?:access|auth|bearer|session|refresh|login)[\s_-])?tokens?"
    r"|(?:vpn|wi-?fi|login|log-in|admin|guest)[\s_-]pass"
    r"|pass(?=\s*[:=]|\s+(?:is|was)\b)|secret(?=\s*[:=])"
)
_CODE = (
    r"pass[\s_-]?codes?|pin(?:[\s_-](?:code|number))?|puk|otp|totp"
    r"|(?:lock|locker|safe|door|padlock)\s+combination|voicemail(?=\s+\d{4}\b)"
    r"|(?:one[\s-]time|single[\s-]use)[\s_-](?:pass)?(?:code|word)s?"
    r"|(?:verification|security|access|login|log-in|sign-in|door|gate|entry|entrance|building|alarm|badge|backup"
    r"|recovery|unlock|safe|lock|locker|sms|text|two-step|mfa|2fa|two-factor|auth(?:entication|enticator)?)"
    r"[\s_-]codes?"
)
_NAMED = re.compile(rf"(?<![^\W_])(?:(?P<code>{_CODE})|(?P<password>{_PASSWORD}))(?![^\W_])", re.I)
# "The code ... is 123456", unless it is a code that work text is full of.
_ANY_CODE = re.compile(
    r"(?<![^\W_])(?<!-)"
    r"(?P<ordinary>(?:charge|cost|project|booking|area|zip|postal|post|country|dialling|error|status|job|billing"
    r"|work|expense)[\s_-])?"
    r"(?:code|authenticator|text(?:ed|s)|sms)(?![^\W_])",
    re.I,
)

# ---------- verbs that introduce one ----------
_VERB = re.compile(
    r"\b(?:typed?|enter(?:ed)?|gets?\s+(?:(?:me|you|us)\s+)?in\s+with"
    r"|log(?:ged)?[\s-]?(?:in|on)\s+(?:with|as|using)"
    r"|(?:unlock|open|join|connect|work)(?:s|ed)?(?:\s+\w+){0,3}?\s+(?:with|on|using))\s+(\S+)",
    re.I,
)
_CHANGED_TO = re.compile(
    r"\b(?:chang|set|reset|updat|switch)\w*\s+(?:\w+\s+){0,3}?(?:password|passphrase|pwd)\s+to\s+(\S+)", re.I
)
_NETWORK_KEY = re.compile(r"\b(?:wi-?fi|network|router|hotspot)\b[^.!?\n]{0,40}\bkey\s+(?:is\s+)?(\S+)", re.I)

# ---------- situations that need one, where no word names it ----------
_NUMBER = r"([*#]?(?:\d{2}-\d{2}-\d{2}|\d{3}[ -]\d{3}|\d{4,8})[*#]?)(?![\w-]|[,.:]\d)"
_AT_A_LOCK = re.compile(
    r"\b(?:doors?|gates?|lockers?|padlock|keypad|alarm|entrance|voicemail)\b[^.!?\n]{0,80}?"
    r"\b(?:is|use|dial|press|(?:punch|key|type|put)(?:\s+in)?|enter|opens?\s+(?:on|with|to))\s+" + _NUMBER,
    re.I,
)
_TEXTED = re.compile(r"\b(?:text|send|sent)(?:ed|s)?\s+(?:me|us|you)\s+" + _NUMBER, re.I)
_NETWORK = re.compile(r"\b(?:wi-?fi|guest\s+network|hotspot|vpn)\b", re.I)

# ---------- what stands between the word and the value ----------
# "now-otter-19" is one value. In "now?" the word stands alone, and in "now:otter" a value comes after it.
_BEFORE_A_VALUE = r""":=,;(\[{<"'`\u201c\u2018"""
_JOINING_WORD = r"(?:now|still|currently)"
_GLUED = rf"""[^\s\w{_BEFORE_A_VALUE}](?:[^\s\w]|_)*+[^\W_]"""
_LINK = re.compile(
    r"\s*(?:\([^)\n]{0,40}\)\s*)?(?:(?:for|to|on|at|in)\s+(?:[\w-]+\s+){1,4}?)?"
    rf"(?:(?:is|was|are)(?:\s+{_JOINING_WORD}(?!{_GLUED}))?\b\s*[:=]?|[:=]|->)\s*",
    re.I,
)
_A_LOGIN = r"\b(?:log|sign)[\s-]?(?:in|on)(?:\s+details?)?"
_LOGIN = re.compile(rf"{_A_LOGIN}\s*(?:(?:is|was|are)\s+|[:=]\s*)(\S+)", re.I)
_LOGIN_FURTHER_ON = re.compile(rf"{_A_LOGIN}\b(?>{_LINK.pattern})(\S+)", re.I)
_JOINED = re.compile(rf"{_JOINING_WORD}[{_BEFORE_A_VALUE}]+", re.I)
_LATER_COLON = re.compile(r"([^.!?\n:=]{0,40}[:=])\s*")
_QUOTED_AFTER = re.compile(
    r"""[^\n"'`\u201c\u2018]{0,40}(?:"([^"\n]{3,80})"|`([^`\n]{3,80})`|\u201c([^\u201d\n]{3,80})\u201d"""
    r"""|(?<!\w)'([^'\n]{3,80})'|\u2018([^\u2019\n]{3,80})\u2019)"""
)
_NAME_AFTER = r"\s+(?:is|was|as|for)\s+(?:\w+\s+){0,3}$"
_QUOTED_BEFORE = re.compile(rf"""["`\u201c]([^"`\u201c\u201d\n]{{3,80}})["`\u201d]{_NAME_AFTER}""", re.I)
_NUMBER_BEFORE = re.compile(rf"(?<!\S)(\d{{4,10}}){_NAME_AFTER}", re.I)
_PLAIN_BEFORE = re.compile(r"(?:^|[.!?:,]\s+)(\S+)\s+(?:is|was)\s+(?:my|the|our)\s+$", re.I)

# ---------- values ----------
_DIGIT_GROUPS = re.compile(r"(?<![\w-])\d{2,4}(?:[ -]\d{2,4}){1,3}(?![\w-])")
_SHORT_CODE = re.compile(
    r"(?<![\w-])[*#]?(?:\d{3,10}|(?=[A-Z]*\d)[A-Z0-9]{4,12}(?:-[A-Z0-9]{4,12})*)[*#]?(?![\w-]|[:.]\d)"
)
_STATED_NUMBER = re.compile(
    r"(?:\b(?:is|was|shows?|showed|said|says|reads|sent)|[:=])\s+"
    r"([*#]?(?:\d{3}[ -]\d{3}|\d{4,8})[*#]?)(?![\w-])",
    re.I,
)
_QUOTED_WORDS = re.compile(r"""(?<!\w)["'`\u201c\u2018]((?:[a-z]+\s+){2,7}[a-z]+)["'`\u201d\u2019](?!\w)""")
_WORD_AND_DIGITS = re.compile(r"([A-Za-z]{5,})\d{2,4}[!?*#]*")
_URL = re.compile(r"\w+://\S+")
_URL_LOGIN = re.compile(r"://[^\s/:@]*:([^\s/@]+)@")
_FIELD = re.compile(
    r"(?:password|passwd|passcode|pwd|pass|\bpw|token|key|secret|\bsig|signature|\bauth|\botp|\bpin)"
    r"=([^\s&;\"']+)",
    re.I,
)
_LONG_PART = re.compile(r"[A-Za-z0-9_]{20,}")
_TOKEN = re.compile(r"\S+")
_SENTENCE_END = re.compile(r"[.!?]+(?:\s|$)|\n\s*\n")

# ---------- what ordinary work text is full of ----------
_HOUR = r"(?:0?[1-9]|1[0-2])(?:[:.][0-5]\d)?"
_TIME = rf"(?:(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?|{_HOUR}(?i:[ap]\.?m))"
_TIMES = rf"(?:(?:{_HOUR}|{_TIME})[-\u2013])?{_TIME}"  # a time, or from one time to another
_A_TIME = re.compile(rf"{_TIMES}[!?]?")
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_MON = r"(?i:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
_MONTH = (
    rf"(?:{_MON}|(?i:sept|january|february|march|april|june|july|august|september|october|november|december))"
)
_YEAR = r"(?:19|20)?\d{2}"
_PLAIN = re.compile(
    r"[A-Z]{1,6}(?:-[A-Z]{1,6})*-[A-Z]{0,3}\d{1,8}"  # a charge code or a record ID
    r"|[A-Z]{2}\d{2,4}|\d{1,3}[A-Z]"  # a flight, a seat
    r"|\d{4}-\d{2}-\d{2}(?:T[\d:.]+Z?)?|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"  # a date
    rf"|{_DAY}{_MON}(?:{_YEAR})?"  # a date with its month's name
    rf"|{_DAY}[/.-]{_MONTH}(?:[/.-]{_YEAR})?"  # not Dec-24, which can be a month and a year
    rf"|{_TIMES}"
    r"|[\d.]+(?:h|hrs?|hours?|m|mins?|minutes?|d|days?|%|x|k)(?:\d{1,2}m?)?"
    r"|[$\u20ac\u00a3]?[\d,]+(?:\.\d+)?|(?:USD|EUR|GBP)\d+|v?\d+(?:\.\d+)+"  # an amount, a version
    r"|[^\s@]+@[^\s@]+\.[A-Za-z]+|\w+://\S+"  # an address, a URL
    r"|[\w.-]+\.(?:docx?|xls[xm]?|pptx?|pdf|csv|txt|md|json|xml|zip|png|jpe?g|eml|msg|py|sql|dwg)"  # a file
    r"|(?:[\w-]+\.)+(?:example|com|org|net)"
)
# Words with a number written straight after them.
_NUMBERED_WORDS = """
    annex appendix batch block building chapter covid draft figure floor group issue iteration level
    meeting module option phase quarter release report revision round route section session sprint stage
    table track version windows workstream zone
"""
_NUMBERED = frozenset(_NUMBERED_WORDS.split())
_COUNTED_WORDS = """
    beta day digit factor fido hour long mid minute month oauth only page part pre saml step way week year
"""
_WORK_WORDS = "|".join(f"{_NUMBERED_WORDS} {_COUNTED_WORDS}".split())
_WORK_PART = (
    r"(?:v?\d{1,4}(?:st|nd|rd|th|(?i:[ap]m))?|\d{1,2}:\d{2}(?:Z|(?i:[ap]m))?|[QH][1-4]|[A-Z]"
    rf"|{_MONTH}|(?i:{_WORK_WORDS})\d{{0,4}})"
)
_WORK_VALUE = re.compile(rf"{_WORK_PART}(?:[.\u2013-]{_WORK_PART})*")  # 2-factor, Phase2-B, Nov-30, Q4-2031
# What follows "the password is" when no password does.
_NOT_A_VALUE_WORDS = """
    a about again all already also always an and any at being broken but by correct different due empty
    fine for from gone good here how i in incorrect invalid is it its just kept lost me missing my
    needed never no not now of off ok old on only or our out password please required reset safe same
    secure sent set shared so somewhere still stored strong that the their then there this to too
    unchanged unknown until up valid very weak what when where which with withheld within without working
    wrong
    you your
"""
_NOT_A_VALUE = frozenset(_NOT_A_VALUE_WORDS.split())


_JOINING = frozenset(
    {"a", "an", "and", "at", "by", "for", "from", "in", "is", "of", "on", "or", "the", "to", "with"}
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


def folded(text: str) -> str:
    """The text as the patterns read it: plain letters, no invisible characters."""
    return _fold(text)[0]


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
    urls = [url.span() for url in _URL.finditer(text)]
    yield from _in_addresses(text, urls)
    for found in _NAMED.finditer(text):
        if not any(start <= found.start() < end for start, end in urls):  # a page about passwords
            yield from _before(text, found.start())
            yield from _after(text, found.end(), found["code"])
    yield from _after_verbs(text)
    yield from _by_situation(text)
    for found in _ANY_CODE.finditer(text):
        stated = _STATED_NUMBER.search(text, found.end(), _sentence_end(text, found.end()))
        if stated and not found["ordinary"]:
            yield stated.span(1)
    for words in _QUOTED_WORDS.finditer(text):
        if not _JOINING & set(words[1].split()):
            yield words.span(1)
    for token in _TOKEN.finditer(text):
        start, end = _trim(text, *token.span())
        if _looks_made_up(text[start:end]):
            yield start, end


def _in_addresses(text: str, urls: list[Span]) -> Iterator[Span]:
    for pattern in (_URL_LOGIN, _FIELD):
        yield from (found.span(1) for found in pattern.finditer(text))
    for start, end in urls:
        yield from (part.span() for part in _LONG_PART.finditer(text, start, end) if _looks_made_up(part[0]))


def _before(text: str, at: int) -> Iterator[Span]:
    """The value in "X is my password", and any odd value earlier in the sentence."""
    since = _sentence_start(text, at)
    for pattern in (_QUOTED_BEFORE, _NUMBER_BEFORE):
        if found := pattern.search(text, since, at):
            yield found.span(1)
    if plain := _PLAIN_BEFORE.search(text, since, at):
        yield from _plain_word(text, *plain.span(1))
    yield from _odd_values(text, since, at)


def _after(text: str, at: int, code: str | None) -> Iterator[Span]:
    """The value in "password: X". `code` is the word itself when its value is a number or a short code."""
    at += text[at : at + 1] == "?"  # "My PIN? 1234"
    end = _sentence_end(text, at)
    if quoted := _QUOTED_AFTER.match(text, at, end):
        yield quoted.span(quoted.lastindex or 0)
    if code:
        yield from _code_values(text, at, end, every=code.lower().endswith("s"))
        return
    link = _LINK.match(text, at) or _later_colon(text, at, end)
    if link and (phrase := _phrase(text, link.end())):
        yield phrase
    elif link and (value := _TOKEN.match(text, link.end())):
        yield from _plain_word(text, *value.span())
    yield from _odd_values(text, at, end)


def _later_colon(text: str, at: int, end: int) -> re.Match[str] | None:
    """The colon in "password for the portal: X", but not the one in "password expired at 8:45am"."""
    colon = _LATER_COLON.match(text, at, end)
    if colon:
        word = next(word for word in _TOKEN.finditer(text, at) if word.end() >= colon.end(1))
        start, stop = _trim(text, *word.span())
        if colon.end(1) <= stop and _A_TIME.fullmatch(text, start, stop):
            return None
    return colon


def _after_verbs(text: str) -> Iterator[Span]:
    for pattern in (_CHANGED_TO, _NETWORK_KEY):
        for found in pattern.finditer(text):
            yield from _plain_word(text, *found.span(1))
    for found in _VERB.finditer(text):
        yield from _odd_values(text, found.start(1), _sentence_end(text, found.start(1)))


def _by_situation(text: str) -> Iterator[Span]:
    """What opens a lock, arrives by text or joins a network, with no word such as "code" beside it."""
    for pattern in (_AT_A_LOCK, _TEXTED):
        yield from (found.span(1) for found in pattern.finditer(text))
    for found in _LOGIN.finditer(text):
        for start, end in _odd_values(text, *found.span(1)):  # only the first: "is broken since Phase2-B"
            joined = _JOINED.match(text, start, end)
            value = _trim(text, joined.end(), end) if joined else (start, end)
            yield value if value[1] - value[0] > 2 else (start, end)
    for found in _LOGIN_FURTHER_ON.finditer(text):
        for start, end in _odd_values(text, *found.span(1)):
            if not _is_work_text(text[start:end]):
                yield start, end
    for found in _NETWORK.finditer(text):
        yield from _odd_values(text, found.end(), _sentence_end(text, found.end()))


def _code_values(text: str, at: int, end: int, *, every: bool) -> Iterator[Span]:
    """The first number, or short run of capitals and digits. Every one after a word such as "codes"."""
    for pattern in (_DIGIT_GROUPS, _SHORT_CODE):
        found = [match.span() for match in pattern.finditer(text, at, end if every else min(end, at + 70))]
        if found:
            yield from found if every else found[:1]
            return


def _phrase(text: str, at: int) -> Span | None:
    """Three or more plain words to the end of the sentence, or four or more to its first comma."""
    sentence = text[at : _sentence_end(text, at)].rstrip(" .!?\n")
    for words, fewest in ((sentence, 3), (sentence.partition(",")[0], 4)):
        plain = [word.strip(",") for word in words.split()]
        if fewest <= len(plain) < 13 and all(w.isalpha() and w.lower() not in _NOT_A_VALUE for w in plain):
            return at, at + len(words)
    return None


def _plain_word(text: str, start: int, end: int) -> Iterator[Span]:
    start, end = _trim(text, start, end)
    word = text[start:end]
    if len(word) > 2 and word.lower() not in _NOT_A_VALUE and not re.fullmatch(r"[A-Za-z]+(?:ed|ing)", word):
        yield start, end


def _odd_values(text: str, at: int, end: int) -> Iterator[Span]:
    """Every value that is not an ordinary word, date or ID."""
    for token in _TOKEN.finditer(text, at, end):
        start, stop = _trim(text, *token.span())
        if _is_odd(text[start:stop]):
            yield start, stop


def _is_odd(value: str) -> bool:
    has_digit = re.search(r"\d", value) is not None
    has_symbol = re.search(r"\w[#$%^&*!?@~+=_]+\w", value) is not None
    has_letter = re.search(r"[^\W\d_]", value) is not None
    return len(value) > 4 and has_letter and (has_digit or has_symbol) and _PLAIN.fullmatch(value) is None


def _is_work_text(value: str) -> bool:
    """Looser than _PLAIN, for what stands further on from a login: "sign in to Teams -> Phase2-B"."""
    parts = value.rstrip("!?").split("/")
    return all(_PLAIN.fullmatch(part) or _WORK_VALUE.fullmatch(part) for part in parts)


def _looks_made_up(value: str) -> bool:
    """With no word beside it, only a value that nobody writes by accident."""
    if _PLAIN.fullmatch(value):
        return False
    if glued := _WORD_AND_DIGITS.fullmatch(value):
        return glued[1].lower() not in _NUMBERED
    if len(value) < 8 or not re.search(r"\d", value) or not re.search(r"[A-Za-z]", value):
        return False
    if len(value) >= 16 and re.fullmatch(r"[\w+=-]+", value) and len(re.findall(r"\d", value)) > 2:
        return value.count("-") < 2 and value.count("_") < 2
    mixed = re.search(r"[a-z]", value) and re.search(r"[A-Z]", value)
    inside = re.search(r"[A-Za-z]\d+[A-Za-z]", value) or re.search(r"[#$%^&*!?@~]", value)
    return bool(mixed and inside) or re.search(r"\w[#$%^&*!~]\w", value) is not None


def _sentence_start(text: str, at: int) -> int:
    return max((end.end() for end in _SENTENCE_END.finditer(text, 0, at)), default=0)


def _sentence_end(text: str, at: int) -> int:
    end = _SENTENCE_END.search(text, at)
    return end.start() if end else len(text)


def _trim(text: str, start: int, end: int) -> Span:
    """Without the punctuation around it. A closing ! or ? stays in: it is often part of a password."""
    while start < end and text[start] in "([{<\"'`\u201c\u2018,;:":
        start += 1
    while start < end and (text[end - 1] in ".,;:>\"'`\u201d\u2019" or _is_unopened(text[start:end])):
        end -= 1
    return start, end


def _is_unopened(value: str) -> bool:
    return any(value[-1] == close and opened not in value for opened, close in ("()", "[]", "{}"))
