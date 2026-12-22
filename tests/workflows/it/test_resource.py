"""Which resource a request means. Every name below is invented. None comes from the development data."""

from core.records import Resource
from workflows.it.resource import named, search_terms


def _resource(resource_id: str, name: str, *aliases: str) -> Resource:
    return Resource(resource_id=resource_id, name=name, aliases=aliases, project_id=None, owner_history=())


LEDGER = _resource("RES-L", "Quillon Ledger", "Old Harbor vault")
LEDGER_ARCHIVE = _resource("RES-A", "Quillon Ledger Archive")


# ---------- named ----------
def test_named_current_name_in_any_case_gives_its_resource() -> None:
    assert named("quillon LEDGER", (LEDGER,)) == "RES-L"


def test_named_former_name_gives_the_current_resource() -> None:
    assert named("Old Harbor vault", (LEDGER_ARCHIVE, LEDGER)) == "RES-L"


def test_named_words_that_two_resources_carry_are_not_guessed() -> None:
    renamed = _resource("RES-N", "Harbor Files", "Quillon Ledger")

    assert named("Quillon Ledger", (LEDGER, renamed)) is None


def test_named_extra_words_around_a_name_give_its_resource() -> None:
    assert named("the Quillon Ledger workspace", (LEDGER,)) == "RES-L"


def test_named_longest_name_in_the_words_is_the_one_meant() -> None:
    assert named("my Quillon Ledger Archive access", (LEDGER, LEDGER_ARCHIVE)) == "RES-A"


def test_named_part_of_only_one_name_gives_its_resource() -> None:
    assert named("Old Harbor", (LEDGER, LEDGER_ARCHIVE)) == "RES-L"


def test_named_part_of_two_names_is_not_guessed() -> None:
    assert named("Quillon", (LEDGER, LEDGER_ARCHIVE)) is None


def test_named_name_inside_a_longer_word_is_not_that_name() -> None:
    assert named("Quillon Ledgerdemain", (LEDGER,)) is None


# ---------- search_terms ----------
def test_search_terms_are_the_whole_mention_then_each_word() -> None:
    assert search_terms("Quillon Ledger folder") == ("Quillon Ledger folder", "Quillon", "Ledger", "folder")


def test_search_terms_leave_out_words_the_directory_refuses() -> None:
    assert search_terms("my Ledger") == ("my Ledger", "Ledger")
