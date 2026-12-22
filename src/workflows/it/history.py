"""M14: the model that reads what the employee said about their access so far (ARCHITECTURE.md §2.4).

One call reads all the texts, because a later one can correct an earlier one. The model points at a text by
its number, and code names the source (D-52). `evidence` holds the quote to that text.
"""

from core.contracts import HistoryClaim, Span
from core.llm.readings import HistoryReading
from core.ports.model import ModelCall, ModelFailure, ModelPort
from workflows.it.evidence import HistoryReader, Said

PROMPT = "v1"


def history_reader(models: ModelPort) -> HistoryReader:
    def read(mention: str, texts: tuple[Said, ...]) -> HistoryClaim | None:
        if not texts:
            return None
        listed = "\n".join(
            f'<text number="{number}">\n{said.text}\n</text>' for number, said in enumerate(texts)
        )
        asked = f"<resource>{mention}</resource>\n{listed}"
        call = ModelCall(call_id="M14", role="reader.mid", prompt_version=PROMPT, input=asked)
        try:
            reading = models.ask(call, HistoryReading).output
        except ModelFailure:
            return None
        if reading.text is None or reading.quote is None or reading.text >= len(texts):
            return None
        span = Span(source_id=texts[reading.text].source_id, quote=reading.quote)
        return HistoryClaim(history=reading.history, span=span)

    return read
