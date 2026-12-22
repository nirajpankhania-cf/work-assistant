"""M5: the model that reads an employee's travel preferences (ARCHITECTURE.md §2.4)."""

from core.contracts import Preferences
from core.ports.model import ModelPort
from core.records import PreferenceNote
from workflows.travel.evidence import PreferenceReader


def preference_reader(models: ModelPort) -> PreferenceReader:
    def read(note: PreferenceNote) -> Preferences | None:
        raise NotImplementedError

    return read
