"""The IT rows of the action table (ARCHITECTURE.md §4.1). The kernel's own rows run before them."""

from core.orchestration.registry import ActionRow

ROWS: tuple[ActionRow, ...] = ()
