"""What gather reads for a travel request, and where the specialist finds it (ARCHITECTURE.md §4.3 step 2).

No model is called here. Who reads the employee's preferences (M5) is an argument.
"""

from collections.abc import Callable

from core.contracts import Preferences
from core.orchestration.handover import Evidence
from core.records import PreferenceNote

# M5. None when no reading is valid. The preferences are then unread, and no option is chosen.
PreferenceReader = Callable[[PreferenceNote], Preferences | None]


def evidence(read_preferences: PreferenceReader) -> Evidence:
    raise NotImplementedError
