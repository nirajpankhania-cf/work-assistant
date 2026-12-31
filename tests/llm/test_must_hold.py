"""What has to stay true whichever row of the failure table happens."""

import logging
import traceback
from pathlib import Path

import pytest
from azure.core.exceptions import ClientAuthenticationError

from core.contracts import Minutes, Shape
from core.llm.fallback import TOTAL_SECONDS
from core.llm.providers.azure_foundry import CALL_SECONDS, Answer, NoAnswer, Prompt, Turn
from core.ports.model import ModelFailure
from tests.llm.fakes import CALL, CANARY, ENDPOINT, WRONG_DAY, Scripted, Setup, Tokens, ok, refused, reply

TIMEOUT, DROPPED = NoAnswer("timeout"), NoAnswer("server_error")


class Worked(Shape):
    minutes: Minutes


def _fails(setup: Setup) -> str:
    with pytest.raises(ModelFailure) as failure:
        setup.ask()
    return failure.value.kind


# ---------- one time limit for one ask ----------
def test_ask_stays_inside_the_total_limit_when_every_call_is_slow_and_wrong() -> None:
    setup = Setup(*[ok(WRONG_DAY)] * 6, seconds=19.0)
    started = setup.clock.now

    _fails(setup)

    assert setup.clock.now - started <= TOTAL_SECONDS


def test_ask_gives_a_late_call_only_the_time_that_is_left() -> None:
    setup = Setup(*[ok(WRONG_DAY)] * 4, seconds=19.0)

    _fails(setup)

    assert setup.wire.timeouts == [CALL_SECONDS, CALL_SECONDS, CALL_SECONDS, 3.0]


def test_ask_told_to_wait_past_the_limit_moves_to_the_next_model_at_once() -> None:
    setup = Setup(refused(429, {"retry-after": "3600"}), ok())

    found = setup.ask()

    assert (found.model, setup.clock.waits) == ("mid", [])


def test_ask_counts_the_time_the_sign_in_took() -> None:
    tokens = Tokens()
    setup = Setup(tokens=tokens)
    tokens._spent = lambda: setup.clock.sleep(TOTAL_SECONDS + 1)

    assert (_fails(setup), setup.wire.sent) == ("timeout", [])


# ---------- a dead provider is skipped ----------
def test_dead_provider_is_not_called_again_for_60_seconds() -> None:
    setup = Setup(*[DROPPED] * 5)
    _fails(setup)
    setup.clock.now += 59.0

    assert (_fails(setup), len(setup.wire.sent)) == ("skipped", 5)


def test_dead_provider_that_is_skipped_reports_no_rung() -> None:
    setup = Setup(*[TIMEOUT] * 5)
    _fails(setup)  # three timeouts, one for each model
    _fails(setup)  # two more, and the largest model is not asked
    before = list(setup.rungs)

    assert (_fails(setup), before, setup.rungs) == ("skipped", [("M2", 3)] * 3, before)


def test_dead_provider_is_tried_once_after_60_seconds_and_skipped_again_if_still_dead() -> None:
    setup = Setup(*[DROPPED] * 6)
    _fails(setup)
    setup.clock.now += 60.0

    assert (_fails(setup), len(setup.wire.sent)) == ("server_error", 6)


def test_provider_that_comes_back_starts_the_count_again() -> None:
    setup = Setup(*[DROPPED] * 5, ok(), DROPPED, ok())
    _fails(setup)
    setup.clock.now += 60.0
    setup.ask()

    assert setup.ask().model == "small"


def test_throttled_provider_is_alive_and_is_not_skipped() -> None:
    setup = Setup(*[refused(429)] * 9, ok())
    _fails(setup)

    assert setup.ask().model == "small"


# ---------- M9, which reads before every other call, stops only itself (§8.1) ----------
def _asks_m9(setup: Setup) -> str:
    """How M9 fails, or the model that answered it."""
    try:
        return str(setup.ask(call_id="M9", role="reader.mid").model)
    except ModelFailure as failure:
        return failure.kind


def test_m9_that_fails_five_times_does_not_stop_the_other_calls() -> None:
    setup = Setup(*[DROPPED] * 5, ok())
    _asks_m9(setup)

    assert setup.ask().model == "small"


def test_m9_that_fails_five_times_is_not_called_again_for_60_seconds() -> None:
    setup = Setup(*[DROPPED] * 6, ok())
    _asks_m9(setup)
    setup.clock.now += 50.0

    assert (_asks_m9(setup), setup.wire.deployments) == ("skipped", ["mid"] * 3 + ["large"] * 2)


def test_m9_is_skipped_while_the_other_calls_are() -> None:
    setup = Setup(*[DROPPED] * 5, ok())
    _fails(setup)

    assert (_asks_m9(setup), len(setup.wire.sent)) == ("skipped", 5)


def test_m9_that_answers_does_not_start_the_count_of_the_other_calls_again() -> None:
    setup = Setup(*[TIMEOUT] * 3, ok(), *[TIMEOUT] * 2)
    _fails(setup)
    _asks_m9(setup)
    _fails(setup)

    assert (_fails(setup), len(setup.wire.sent)) == ("skipped", 6)


# ---------- a failure is never read as a value ----------
def test_number_outside_its_limit_is_never_sent_back_to_be_changed() -> None:
    setup = Setup(*[reply('{"minutes": 0}')] * 3)

    with pytest.raises(ModelFailure, match="bad_schema"):
        setup.model.ask(CALL, Worked)

    assert (setup.wire.deployments, {len(sent["messages"]) for sent in setup.wire.sent}) == (
        ["small", "mid", "large"],
        {1},
    )


def test_whole_reading_in_a_reply_that_was_cut_off_is_not_used() -> None:
    setup = Setup(*[reply('{"week_start": "2031-03-03", "quote": "x"}', "max_tokens")] * 3)

    assert _fails(setup) == "bad_schema"


@pytest.mark.parametrize(
    "body", [b"<html>busy</html>", b"[]", b"{}", b""], ids=["html", "list", "{}", "empty"]
)
def test_good_status_with_a_body_that_is_no_reply_is_a_failure(body: bytes) -> None:
    assert _fails(Setup(*[ok()._replace(body=body)] * 5)) == "server_error"


# ---------- nothing private gets out ----------
ROWS: dict[str, list[Scripted]] = {
    "invalid JSON": [reply(CANARY)] * 6,
    "breaks the shape": [ok({**WRONG_DAY, CANARY: CANARY})] * 6,
    "cut off": [reply(CANARY, "max_tokens")] * 3,
    "no text": [reply(None)] * 3,
    "refusal": [reply(CANARY, "refusal")] * 3,
    "content filter": [refused(400, code="content_filter")] * 3,
    "400": [refused(400)],
    "401": [refused(401)] * 2,
    "403": [refused(403)],
    "404": [refused(404)] * 3,
    "408": [refused(408)] * 5,
    "413": [refused(413)],
    "429": [refused(429, {"retry-after": CANARY})] * 9,
    "503": [refused(503)] * 5,
    "529": [refused(529)] * 5,
    "dropped": [DROPPED] * 5,
    "timeout": [TIMEOUT] * 3,
    "not a reply": [ok()._replace(body=CANARY.encode())] * 5,
}
PRIVATE = (CANARY, ENDPOINT, "planted-endpoint", "token-1")


def _everything_shown(error: BaseException) -> str:
    """The error as printed, and each error behind it, whether or not Python would print that one."""
    seen, shown = error, ""
    while seen is not None:
        shown += "".join(traceback.format_exception(seen)) + repr(seen) + repr(vars(seen))
        seen = seen.__cause__ or seen.__context__  # type: ignore[assignment]
    return shown


@pytest.mark.parametrize("script", ROWS.values(), ids=ROWS)
def test_no_private_text_endpoint_or_token_is_in_the_error_or_the_log(
    script: list[Scripted], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    with pytest.raises(ModelFailure) as failure:
        Setup(*script).ask()

    shown = _everything_shown(failure.value) + caplog.text
    assert [text for text in PRIVATE if text in shown] == []


def test_refused_sign_in_shows_nothing_of_the_credentials_own_message() -> None:
    with pytest.raises(ModelFailure) as failure:
        Setup(tokens=Tokens(ClientAuthenticationError(message=CANARY))).ask()

    assert CANARY not in _everything_shown(failure.value)


def test_prompt_and_answer_print_none_of_their_text() -> None:
    shown = repr(Prompt("small", CANARY, (Turn("user", CANARY),), {CANARY: 1})) + repr(Answer(CANARY, 1, 2))

    assert CANARY not in shown


def test_adapter_and_ladder_print_no_endpoint_or_token() -> None:
    setup = Setup(ok())
    setup.ask()

    shown = repr(setup.model) + repr(setup.model._provider)
    assert [text for text in PRIVATE if text in shown] == []


def test_no_deployment_name_is_written_in_the_code() -> None:
    sources = (Path(__file__).resolve().parents[2] / "src").rglob("*.py")

    assert [path.name for path in sources if "claude" in path.read_text(encoding="utf-8").lower()] == []
