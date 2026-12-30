"""The failure table of the model adapter, one row per test case, through the real Azure adapter."""

import pytest
from azure.identity import CredentialUnavailableError

from core.llm.fallback import UnknownPrompt
from core.llm.providers.azure_foundry import NoAnswer
from core.ports.model import FailureKind, ModelFailure
from tests.llm.fakes import (
    CALL,
    CANARY,
    ENDPOINT,
    WRONG_DAY,
    Reading,
    Setup,
    Tokens,
    ok,
    refused,
    reply,
)

TIMEOUT, DROPPED = NoAnswer("timeout"), NoAnswer("server_error")
FILTERED = refused(400, code="content_filter")
INNER_FILTERED = refused(400, code="BadRequest", innererror={"code": "ResponsibleAIPolicyViolation"})
NOT_JSON = reply(f"The week of {CANARY}")


# ---------- a good reply ----------
def test_ask_returns_the_reading_with_the_deployment_and_the_tokens_of_the_call_that_answered() -> None:
    found = Setup(ok()).ask()

    assert (found.output, found.model, found.input_tokens, found.output_tokens) == (
        Reading.model_validate_json(f'{{"week_start": "2031-03-03", "quote": "{CANARY}"}}'),
        "small",
        360,
        50,
    )


def test_ask_sends_the_instructions_apart_from_the_text_and_a_schema_with_no_forced_tool() -> None:
    setup = Setup(ok())

    setup.ask()

    [body] = setup.wire.sent
    assert (body["system"], body["messages"]) == (
        "Read the note.",
        [{"role": "user", "content": CALL.input}],
    )
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "tools" not in body and "tool_choice" not in body


def test_ask_calls_the_messages_route_with_a_bearer_token() -> None:
    setup = Setup(ok())

    setup.ask()

    assert (setup.wire.urls, setup.wire.headers[0]["authorization"]) == (
        [f"{ENDPOINT}/anthropic/v1/messages"],
        "Bearer token-1",
    )


def test_ask_twice_gets_one_token() -> None:
    setup = Setup(ok(), ok())

    setup.ask()
    setup.ask()

    assert setup.tokens.given == 1


# ---------- the failure table: each row never recovers ----------
@pytest.mark.parametrize(
    ("script", "kind", "deployments", "waits"),
    [
        ([NOT_JSON] * 6, "bad_schema", ["small", "small", "mid", "mid", "large", "large"], []),
        ([ok(WRONG_DAY)] * 6, "bad_schema", ["small", "small", "mid", "mid", "large", "large"], []),
        ([reply('{"week_st', "max_tokens")] * 3, "bad_schema", ["small", "mid", "large"], []),
        ([reply(None)] * 3, "bad_schema", ["small", "mid", "large"], []),
        ([reply("")] * 3, "bad_schema", ["small", "mid", "large"], []),
        ([reply(None, "refusal")] * 3, "content_filter", ["small", "mid", "large"], []),
        ([FILTERED] * 3, "content_filter", ["small", "mid", "large"], []),
        ([INNER_FILTERED] * 3, "content_filter", ["small", "mid", "large"], []),
        ([refused(400)], "bad_schema", ["small"], []),
        ([refused(413)], "bad_schema", ["small"], []),
        ([refused(401)] * 2, "not_configured", ["small", "small"], []),
        ([refused(403)], "not_configured", ["small"], []),
        ([refused(404)] * 3, "not_configured", ["small", "mid", "large"], []),
        ([refused(429)] * 9, "throttled", ["small"] * 3 + ["mid"] * 3 + ["large"] * 3, [1.0, 2.0] * 3),
        (
            [refused(429, {"retry-after": "7"})] * 9,
            "throttled",
            ["small"] * 3 + ["mid"] * 3 + ["large"] * 3,
            [7.0] * 6,
        ),
        # Five in a row with no service is a dead provider, so the sixth call is not made.
        ([refused(503)] * 5, "server_error", ["small"] * 3 + ["mid"] * 2, [1.0, 2.0, 1.0]),
        ([refused(529)] * 5, "server_error", ["small"] * 3 + ["mid"] * 2, [1.0, 2.0, 1.0]),
        ([DROPPED] * 5, "server_error", ["small"] * 3 + ["mid"] * 2, [1.0, 2.0, 1.0]),
        # 20 seconds each, so each model is asked once and the total limit of 60 is used up.
        ([TIMEOUT] * 3, "timeout", ["small", "mid", "large"], []),
        # A 408 is a timeout too. Only the last model is tried again.
        ([refused(408)] * 4, "timeout", ["small", "mid", "large", "large"], [1.0]),
    ],
    ids=[
        "invalid JSON: one repair",
        "JSON that breaks the shape: one repair",
        "cut off: next model, no repair",
        "no text: next model",
        "empty text: next model",
        "refusal: next model",
        "content filter: next model, never the same one",
        "content filter named in the inner error",
        "400: our request is wrong",
        "413: our request is too large",
        "401: one new token, then stop",
        "403: stop",
        "404: next deployment",
        "429: two retries with backoff",
        "429 with retry-after: waits as asked",
        "503",
        "529",
        "dropped connection",
        "timeout",
        "408",
    ],
)
def test_ask_that_never_recovers_ends_in_one_model_failure(
    script: list[object], kind: FailureKind, deployments: list[str], waits: list[float]
) -> None:
    setup = Setup(*script)  # type: ignore[arg-type]

    with pytest.raises(ModelFailure) as failure:
        setup.ask()

    assert (failure.value.call_id, failure.value.kind) == ("M2", kind)
    assert (setup.wire.deployments, setup.clock.waits) == (deployments, waits)


# ---------- the failure table: each row recovers ----------
@pytest.mark.parametrize(
    ("script", "deployments"),
    [
        ([NOT_JSON, ok()], ["small", "small"]),
        ([reply('{"week_st', "max_tokens"), ok()], ["small", "mid"]),
        ([FILTERED, ok()], ["small", "mid"]),
        ([refused(401), ok()], ["small", "small"]),
        ([refused(404), ok()], ["small", "mid"]),
        ([refused(503), refused(503), ok()], ["small", "small", "small"]),
        ([TIMEOUT, ok()], ["small", "mid"]),
        ([refused(429)] * 3 + [ok()], ["small", "small", "small", "mid"]),
    ],
    ids=["repair", "cut off", "filter", "expired token", "no deployment", "5xx", "timeout", "throttled"],
)
def test_ask_that_recovers_gives_the_reading_of_the_model_that_answered(
    script: list[object], deployments: list[str]
) -> None:
    setup = Setup(*script)  # type: ignore[arg-type]

    found = setup.ask()

    assert (found.output.quote, found.model, setup.wire.deployments) == (CANARY, deployments[-1], deployments)


def test_ask_after_an_expired_token_sends_the_new_one() -> None:
    setup = Setup(refused(401), ok())

    setup.ask()

    assert [sent["authorization"] for sent in setup.wire.headers] == ["Bearer token-1", "Bearer token-2"]


def test_ask_with_no_sign_in_makes_no_call() -> None:
    setup = Setup(tokens=Tokens(CredentialUnavailableError(message=f"{CANARY} tenant")))

    with pytest.raises(ModelFailure, match=r"^M2: not_configured$"):
        setup.ask()

    assert setup.wire.sent == []


# ---------- no larger model, or none at all ----------
def test_ask_the_largest_model_has_no_next_one() -> None:
    setup = Setup(FILTERED)

    with pytest.raises(ModelFailure, match="content_filter"):
        setup.ask(role="reader.large")

    assert setup.wire.deployments == ["large"]


def test_ask_a_role_with_no_deployment_is_skipped_with_no_call() -> None:
    setup = Setup()

    with pytest.raises(ModelFailure, match=r"^M2: skipped$"):
        setup.ask(role="writer")


def test_ask_with_no_instructions_for_the_version_is_a_mistake_and_not_a_model_failure() -> None:
    with pytest.raises(UnknownPrompt, match="M2 v9"):
        Setup().ask(prompt_version="v9")


# ---------- the repair (experiment of 2026-12-18) ----------
def test_repair_shows_the_model_its_answer_and_the_rule_it_broke() -> None:
    setup = Setup(ok(WRONG_DAY), ok())

    setup.ask()

    [_, answer, complaint] = setup.wire.sent[1]["messages"]
    assert (answer["role"], '"2031-03-05"' in answer["content"]) == ("assistant", True)
    assert (complaint["role"], "not a Monday" in complaint["content"]) == ("user", True)


# ---------- a timeout goes to the next model ----------
def test_ask_after_one_timeout_gets_the_next_models_answer_at_once() -> None:
    setup = Setup(TIMEOUT, ok())
    started = setup.clock.now

    found = setup.ask()

    assert (found.model, setup.wire.deployments, setup.clock.now - started) == ("mid", ["small", "mid"], 20.0)


def test_ask_after_a_timeout_on_the_largest_model_tries_it_once_more() -> None:
    setup = Setup(TIMEOUT, ok())

    found = setup.ask(role="reader.large")

    assert (found.model, setup.wire.deployments, setup.clock.waits) == ("large", ["large", "large"], [1.0])


def test_ask_the_largest_model_that_times_out_twice_is_not_tried_a_third_time() -> None:
    setup = Setup(TIMEOUT, TIMEOUT)

    with pytest.raises(ModelFailure, match="timeout"):
        setup.ask(role="reader.large")

    assert setup.wire.deployments == ["large", "large"]


def test_ask_with_timeouts_on_every_model_asks_each_once_and_ends_at_60_seconds() -> None:
    setup = Setup(TIMEOUT, TIMEOUT, TIMEOUT)
    started = setup.clock.now

    with pytest.raises(ModelFailure, match="timeout"):
        setup.ask()

    assert (setup.wire.deployments, setup.clock.now - started) == (["small", "mid", "large"], 60.0)


# ---------- the rungs that were used (§7.2, §8.1) ----------
def test_ask_that_gets_a_503_once_reports_the_retry_as_rung_2() -> None:
    setup = Setup(refused(503), ok())

    setup.ask()

    assert setup.rungs == [("M2", 2)]


def test_ask_that_repairs_a_reply_reports_rung_1() -> None:
    setup = Setup(NOT_JSON, ok())

    setup.ask()

    assert setup.rungs == [("M2", 1)]


def test_ask_that_moves_to_the_next_model_reports_two_retries_and_then_rung_3() -> None:
    setup = Setup(*[refused(503)] * 3, ok())

    setup.ask()

    assert setup.rungs == [("M2", 2), ("M2", 2), ("M2", 3)]


def test_ask_that_times_out_reports_the_next_model_as_rung_3() -> None:
    setup = Setup(TIMEOUT, ok())

    setup.ask()

    assert setup.rungs == [("M2", 3)]


def test_ask_the_largest_model_that_times_out_reports_its_second_try_as_rung_2() -> None:
    setup = Setup(TIMEOUT, ok())

    setup.ask(role="reader.large")

    assert setup.rungs == [("M2", 2)]


def test_ask_that_is_answered_at_once_reports_no_rung() -> None:
    setup = Setup(ok())

    setup.ask()

    assert setup.rungs == []


def test_ask_with_a_report_that_fails_still_gives_the_reading() -> None:
    def fails(_call_id: str, _rung: int) -> None:
        raise OSError("no room")

    setup = Setup(TIMEOUT, ok(), fell_back=fails)

    assert setup.ask().model == "mid"
