"""M5: the model that reads an employee's travel preferences (ARCHITECTURE.md §2.4).

The model gives flat readings (D-52). Code names the source. `evidence` holds each quote to the note.
"""

from core.contracts import PreferenceConstraint, Preferences, Span
from core.llm.readings import PreferenceReading
from core.ports.model import ModelCall, ModelFailure, ModelPort
from core.records import PreferenceNote
from workflows.travel.evidence import PreferenceReader, Stated

PROMPT = "v2"


def preference_reader(models: ModelPort) -> PreferenceReader:
    def read(note: PreferenceNote) -> Stated | None:
        text = f"<note>\n{note.text}\n</note>"
        call = ModelCall(call_id="M5", role="reader.mid", prompt_version=PROMPT, input=text)
        try:
            reading = models.ask(call, PreferenceReading).output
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
        return Stated(preferences=preferences, refundable_quote=reading.refundable_quote)

    return read
