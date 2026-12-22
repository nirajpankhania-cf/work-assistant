"""M14: the model that reads what the employee said about their access so far (ARCHITECTURE.md §2.4)."""

from core.contracts import HistoryClaim
from core.ports.model import ModelPort
from workflows.it.evidence import HistoryReader, Said


def history_reader(models: ModelPort) -> HistoryReader:
    def read(mention: str, texts: tuple[Said, ...]) -> HistoryClaim | None:
        raise NotImplementedError

    return read
