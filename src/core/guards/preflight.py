"""The seal (ARCHITECTURE.md §5.1)."""

from core.contracts import Draft, SealedDraft, WriteExtras
from core.guards.material import material, material_hash
from core.journal import DraftJournal


def seal(journal: DraftJournal, task_id: str, draft: Draft, write_extras: WriteExtras) -> SealedDraft:
    """Writes the draft as a new row. A later draft for the task is the next attempt, never an update.

    The ID is built from the task and the attempt only, with no clock and no randomness. SealedDraft refuses
    extras of another kind before anything is written.
    """
    attempt = len(journal.sealed_drafts(task_id)) + 1
    sealed = SealedDraft(
        sealed_id=f"{task_id}/draft-{attempt}",
        task_id=task_id,
        draft_attempt=attempt,
        material=draft,
        write_extras=write_extras,
        material_hash=material_hash(material(draft.model_dump(mode="json"))),
    )
    journal.record_sealed_draft(sealed)
    return sealed
