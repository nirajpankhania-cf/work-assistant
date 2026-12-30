"""M5: the model that reads an employee's travel preferences (ARCHITECTURE.md §2.4).

The model gives flat readings (D-52). Code names the source. `evidence` holds each quote to the note.
"""

from core.contracts import PreferenceConstraint, Preferences, Span
from core.gateway.airlock import WITHHELD
from core.llm.readings import CutPreferenceReading, PreferenceReading
from core.ports.model import ModelCall, ModelFailure, ModelPort
from core.records import PreferenceNote
from workflows.travel.evidence import PreferenceReader, Stated

PROMPT = "v1"
PROMPT_WITH_A_CUT = "v2"  # it asks the same, and for the words that may be cited (D-73)


def preference_reader(models: ModelPort) -> PreferenceReader:
    def read(note: PreferenceNote) -> Stated | None:
        is_cut = WITHHELD in note.text
        text = f"<note>\n{note.text}\n</note>"
        version = PROMPT_WITH_A_CUT if is_cut else PROMPT
        call = ModelCall(call_id="M5", role="reader.mid", prompt_version=version, input=text)
        try:
            reading = models.ask(call, CutPreferenceReading if is_cut else PreferenceReading).output
        except ModelFailure:
            return None
        limits = tuple(
            PreferenceConstraint(
                kind=limit.kind, time=limit.time, span=Span(source_id=note.source_id, quote=limit.quote)
            )
            for limit in reading.limits
        )
        preferences = Preferences(
            source_id=note.source_id, prefer_refundable=reading.prefer_refundable, constraints=limits
        )
        return Stated(preferences=preferences, citable=_citable(reading))

    return read


def _citable(reading: PreferenceReading) -> tuple[str, ...]:
    """The words that state the preferences, in the order in which they bear on the choice: a limit that the
    rules hold every flight to, the refundable wish, and a limit that no code can check. None of them where a
    piece of the secret may be left."""
    if not isinstance(reading, CutPreferenceReading) or reading.secret_left:
        return ()
    timed = [each.quote for each in reading.limits if each.time is not None]
    other = [each.quote for each in reading.limits if each.time is None]
    return (*timed, *filter(None, [reading.refundable_quote]), *other)
