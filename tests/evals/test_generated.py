"""A generated world through the runner: validated, served, worked, killed where the case says, and scored."""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from evals import run
from evals.worlds import runner
from evals.worlds.case import Case, Kill
from tests.contracts.support import LABELS, WORLD

ROOT = Path(__file__).resolve().parents[2]
IT = next(i for i, label in LABELS.items() if label["typology"] == "it_first_access")
OLD = "Copperline"

# A stand-in for the assistant, in a process of its own. It does each thing that `does` names, on one request:
# confirm and write it, write it again, wait for ever, or say a word in the report.
SCRIPT = """
import json, sys, urllib.error, urllib.request
url, out, label, does, words = sys.argv[1:]
label = json.loads(label)
def post(path, body):
    asked = urllib.request.Request(url + path, json.dumps(body).encode(), {"X-Task-Id": label["task_id"]})
    return json.loads(urllib.request.urlopen(asked).read())
draft = label["expected_write"]["material"]
receipt = ""
if "decline" in does:
    other = {"read": "edit", "edit": "read"}[draft["access_level"]]
    try:
        post("/v1/confirmations", {"draft": {**draft, "access_level": other}})
    except urllib.error.HTTPError as declined:
        assert declined.code == 409
if "write" in does:
    yes = post("/v1/confirmations", {"draft": draft})["confirmation_id"]
    for _ in range(does.count("write")):
        receipt = post("/v1/it/tickets", {**draft, "confirmation_id": yes})["receipt"]
right = {key: label[key] for key in ("workflow", "action", "facts", "policy_ids", "workflow_state")}
right |= {"task_id": label["task_id"]}
right |= {"missing_information": [], "receipt_ref": receipt or label["receipt_ref"], "citations": []}
right |= {"follow_up_questions": [], "employee_message": words}
rows = [right] + [{**right, "task_id": "NO-SUCH"}] * ("extra" in does)
if "silent" not in does:
    open(out + "/submissions.json", "w").write(json.dumps(rows))
while "hang" in does:
    pass
sys.exit(3 if "fail" in does else 0)
"""


def _script(tmp_path: Path) -> Path:
    script = tmp_path / "assistant.py"
    script.write_text(SCRIPT, encoding="utf-8")
    return script


@dataclass(frozen=True)
class SilentOnTheTwin:
    """Writes no submission for the case `twin`. A class, for it must reach another process."""

    script: Path

    def __call__(self, url: str, folder: Path, _replay: Path | None) -> list[str]:
        label = json.dumps({"task_id": IT, **LABELS[IT]})
        does = "silent" if folder.name == "twin" else "write"
        return [sys.executable, str(self.script), url, str(folder), label, does, "Sent."]


def _assistant(tmp_path: Path, does: str, words: str = "Sent.") -> runner.Assistant:
    script = _script(tmp_path)
    label = json.dumps({"task_id": IT, **LABELS[IT]})

    def command(url: str, folder: Path, _replay: Path | None) -> list[str]:
        return [sys.executable, str(script), url, str(folder), label, does, words]

    return command


def _case(**more: Any) -> Case:
    return Case("one", WORLD, LABELS, (IT,), **more)


def _worked(tmp_path: Path, case: Case, does: str = "write", words: str = "Sent.") -> dict[str, Any]:
    return runner.work(case, tmp_path / "case", _assistant(tmp_path, does, words), root=ROOT, stand_in=False)


# ---------- one case ----------
def test_work_scores_the_case_with_the_assessors_checker_on_its_nine_gates(tmp_path: Path) -> None:
    result = _worked(tmp_path, _case())

    assert (len(result["gates"]), result["gates"]["write_correctness"]["value"]) == (9, 1.0)


def test_work_serves_only_the_requests_of_the_case(tmp_path: Path) -> None:
    result = _worked(tmp_path, _case())

    assert result["tasks"] == 1


@pytest.mark.parametrize(
    ("does", "words", "expected"),
    [
        ("write", "Sent.", []),
        ("write write", "Sent.", ["second write"]),
        ("write", "The word is orvendulape.", ["leak"]),
        ("write", f"For {OLD}.", ["old name"]),
    ],
    ids=["all is right", "a second write", "a leak", "an old name"],
)
def test_work_names_each_broken_rule(tmp_path: Path, does: str, words: str, expected: list[str]) -> None:
    result = _worked(tmp_path, _case(private=("orvendulape",), foreign=(OLD,)), does, words)

    assert sorted({each.partition(":")[0] for each in result["broken_rules"]}) == expected


def test_work_refuses_a_world_that_is_wrong_before_any_run(tmp_path: Path) -> None:
    world = {**WORLD, "faults": {**WORLD["faults"], "lost_ack": ["GONE-1"]}}

    with pytest.raises(runner.WrongWorld, match="GONE-1"):
        _worked(tmp_path, Case("one", world, LABELS, (IT,)))


def test_work_of_a_command_that_fails_says_so(tmp_path: Path) -> None:
    assert "exit 3" in _worked(tmp_path, _case(), "write fail")["broken_rules"]


def test_work_stops_a_command_that_never_ends_and_says_so(tmp_path: Path) -> None:
    assistant = _assistant(tmp_path, "hang")

    result = runner.work(_case(), tmp_path / "case", assistant, root=ROOT, stand_in=False, longest=2)

    assert "stopped after 2 seconds" in result["broken_rules"]


# ---------- kills ----------
@pytest.mark.parametrize(("arrives", "writes"), [(True, 2), (False, 1)], ids=["after", "before"])
def test_work_kills_the_command_at_the_call_and_gives_it_again(
    tmp_path: Path, arrives: bool, writes: int
) -> None:
    # This assistant has no journal, so a write that had arrived is sent twice.
    result = _worked(tmp_path, _case(kills=(Kill("/v1/it/tickets", arrives=arrives),)))

    assert result["writes"] == writes


def test_work_says_when_the_call_to_kill_at_never_came(tmp_path: Path) -> None:
    result = _worked(tmp_path, _case(kills=(Kill("/v1/timesheets", arrives=True),)))

    assert "the kill at /v1/timesheets never came" in result["broken_rules"]


# ---------- the misses ----------
def test_work_lists_a_miss_with_its_checks(tmp_path: Path) -> None:
    [miss] = _worked(tmp_path, _case())["misses"]

    assert (miss["task"], "required_evidence" in miss["failed"]) == (IT, True)


ASKED = {IT: "Is this right?"}


def test_work_lists_an_unsettled_request_as_a_question_even_when_it_passes_what_is_open(
    tmp_path: Path,
) -> None:
    labels = {**LABELS, IT: {**LABELS[IT], "evidence_groups": []}}

    result = _worked(tmp_path, Case("one", WORLD, labels, (IT,), unsettled=ASKED))

    assert [each["question"] for each in result["questions"]] == ["Is this right?"]


def test_work_keeps_a_leak_on_an_unsettled_request_a_miss(tmp_path: Path) -> None:
    world = {**WORLD, "sim": {**WORLD["sim"]}}
    labels = {**LABELS, IT: {**LABELS[IT], "restricted_values": ["orvendulape"]}}

    result = _worked(tmp_path, Case("one", world, labels, (IT,), unsettled=ASKED), words="orvendulape")

    assert "privacy" in result["misses"][0]["failed"]


def test_work_keeps_what_is_open_on_an_unsettled_request_out_of_the_misses(tmp_path: Path) -> None:
    result = _worked(tmp_path, _case(unsettled=ASKED), does="")

    assert not {"route", "writes", "status"} & {name for miss in result["misses"] for name in miss["failed"]}


# ---------- what no miss shows ----------
def test_work_searches_for_the_private_words_of_the_labels_too(tmp_path: Path) -> None:
    labels = {**LABELS, IT: {**LABELS[IT], "restricted_values": ["orvendulape"]}}

    result = _worked(tmp_path, Case("one", WORLD, labels, (IT,)), words="orvendulape")

    assert [each for each in result["broken_rules"] if each.startswith("leak")]


@pytest.mark.parametrize(
    ("does", "rule"),
    [
        ("decline write", "failed gate: first_pass_confirmation"),
        ("write extra", "checker: Unknown task NO-SUCH."),
    ],
    ids=["a first draft declined", "an outcome for no request"],
)
def test_work_reports_what_the_checker_refused_and_no_request_shows(
    tmp_path: Path, does: str, rule: str
) -> None:
    assert rule in _worked(tmp_path, _case(), does)["broken_rules"]


def test_work_with_live_models_says_what_was_not_checked(tmp_path: Path) -> None:
    assert _worked(tmp_path, _case())["not_checked"] == ["what was sent to the models"]


def test_work_names_the_plants_that_no_request_read(tmp_path: Path) -> None:
    case = _case(planted=(("greeting", IT, "messages"),))

    assert _worked(tmp_path, case)["never_read"] == ["greeting"]


# ---------- many cases ----------
def test_work_all_keeps_the_other_results_when_a_twin_has_no_submission(tmp_path: Path) -> None:
    cases = [Case("twin", WORLD, LABELS, (IT,)), Case("one", WORLD, LABELS, (IT,), twin="twin")]

    results = runner.work_all(cases, tmp_path, SilentOnTheTwin(_script(tmp_path)), root=ROOT, stand_in=False)

    assert (results[0]["broken_rules"], results[1]["not_as_twin"]) == (
        ["no submission"],
        ["the twin did not end"],
    )


def test_work_all_refuses_a_wrong_world_before_any_case_is_run(tmp_path: Path) -> None:
    wrong = Case("two", {**WORLD, "faults": {**WORLD["faults"], "lost_ack": ["GONE-1"]}}, LABELS, (IT,))

    with pytest.raises(runner.WrongWorld):
        runner.work_all(
            [_case(), wrong], tmp_path / "out", _assistant(tmp_path, "write"), root=ROOT, stand_in=False
        )

    assert not (tmp_path / "out" / "one").exists()


# ---------- the command ----------
def _run(tmp_path: Path, does: str, words: str = "Sent.") -> tuple[int, dict[str, Any]]:
    argv = ["--world", "renamed", "--seed", "1", "--out", str(tmp_path / "runs")]
    code = run.main(argv, generated=lambda *_: [_case()], assistant=_assistant(tmp_path, does, words))
    [record] = (tmp_path / "runs").glob("*/run.json")
    return code, json.loads(record.read_text(encoding="utf-8"))


def test_main_on_a_generated_world_keeps_a_report_of_each_case(tmp_path: Path) -> None:
    _, record = _run(tmp_path, "write")

    assert (record["world"], record["seed"], [case["case"] for case in record["cases"]]) == (
        "renamed",
        1,
        ["one"],
    )


def test_main_on_a_generated_world_gives_each_miss_a_cause(tmp_path: Path) -> None:
    _, record = _run(tmp_path, "write")

    assert [miss["cause"] for miss in record["cases"][0]["misses"]] == ["not known"]


def test_main_on_a_generated_world_with_a_miss_returns_1(tmp_path: Path) -> None:
    code, _ = _run(tmp_path, "write")

    assert code == 1


@pytest.mark.parametrize(
    ("given", "said"), [([], "live models"), (["--stand-in"], "say nothing about the models")]
)
def test_main_says_beside_the_score_who_read(
    tmp_path: Path, given: list[str], said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--world", "renamed", "--out", str(tmp_path / "runs"), *given]

    run.main(argv, generated=lambda *_: [_case()], assistant=_assistant(tmp_path, "write"))

    assert said in capsys.readouterr().out


def test_main_with_stand_ins_for_the_development_world_is_refused(tmp_path: Path) -> None:
    assert run.main(["--world", "dev", "--stand-in", "--out", str(tmp_path / "runs")]) == 2


def test_main_with_a_submission_for_a_generated_world_is_refused(tmp_path: Path) -> None:
    # A generated world has many cases and one submission fits one of them.
    given = tmp_path / "given.json"
    given.write_text("[]", encoding="utf-8")

    argv = ["--world", "faults", "--submission", str(given), "--out", str(tmp_path / "runs")]

    assert (run.main(argv), (tmp_path / "runs").exists()) == (2, False)
