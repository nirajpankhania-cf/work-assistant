"""The Travel rules, against AQ-TRAVEL-2026. Each test names the clause it checks.

Clauses of AQ-TRAVEL-2026, numbered as the policy numbers them:
  C2 estimate   C3 limit by tier   C4 itinerary   C5 choosing an option   C6 exceptions
C1 (what a request records), C7 (charge code) and C8 (changes) are not rules over an option.
Every value below is invented. None comes from the development data.
"""

import itertools
from datetime import date, time, timedelta
from typing import Literal

import pytest

from core import contracts as c
from core import records as r
from workflows.travel import rules

# AQ-TRAVEL-2026 as PolicyParams. These are the policy's numbers, which the rules must not hold themselves.
POLICY = c.PolicyParams(
    limit_usd_by_tier=((1, 900), (2, 650), (3, 650)),
    same_day_departure_from=time(12),
    same_day_return_until=time(16),
    arrival_buffer_minutes=120,
    departure_buffer_minutes=90,
    service_desk_queue="Desk",
)
EVENT_DAY = date(2031, 3, 12)
NO_PREFERENCES = c.Preferences(source_id="PREF-A", prefer_refundable=False)
FLIGHT = r.Leg(depart=time(8), arrive=time(9))
HOME = r.Leg(depart=time(20), arrive=time(21))  # leaves late enough after any event in these tests


def _option(
    fare: int = 300,
    ground: int = 40,
    lodging: r.Lodging | None = None,
    option_id: str = "OPT-A",
    fare_refundable: bool = True,
) -> r.TravelOption:
    return r.TravelOption(
        option_id=option_id,
        outbound=FLIGHT,
        inbound=FLIGHT,
        fare_usd=fare,
        fare_refundable=fare_refundable,
        lodging=lodging,
        ground_usd=ground,
    )


def _event(start: time, end: time) -> r.CalendarEvent:
    return r.CalendarEvent(
        event_id="EV-A",
        day=EVENT_DAY,
        start=start,
        end=end,
        private=False,
        response="accepted",
        status="confirmed",
        title="Client workshop",
        location=None,
        organizer="host@client.example",
        attendees=(),
    )


# ---------- C2 estimate ----------
@pytest.mark.parametrize(
    ("option", "expected"),
    [
        (_option(300, 40, r.Lodging(nights=2, nightly_rate_usd=100, taxes_usd=30, refundable=True)), 600),
        (_option(300, 40), 340),
    ],
    ids=["two nights, each with its taxes", "same-day trip with no room"],
)
def test_estimate_c2_is_fare_plus_every_night_with_its_taxes_plus_ground(
    option: r.TravelOption, expected: int
) -> None:
    assert rules.estimate(option) == expected


# ---------- C3 limit by tier ----------
@pytest.mark.parametrize(
    ("tier", "expected"), [(1, 900), (2, 650), (3, 650)], ids=["tier 1", "tier 2", "tier 3"]
)
def test_limit_c3_is_the_policy_limit_for_the_destination_tier(tier: int, expected: int) -> None:
    assert rules.limit(r.City(city_id="CITY-X", city="Lakeside", tier=tier), POLICY) == expected


def test_limit_c3_for_a_tier_the_policy_does_not_name_is_unknown() -> None:
    assert rules.limit(r.City(city_id="CITY-X", city="Lakeside", tier=4), POLICY) is None


# ---------- C4 itinerary ----------
@pytest.mark.parametrize(
    ("start", "expected"),
    [(time(11, 59), EVENT_DAY - timedelta(days=1)), (time(12), EVENT_DAY)],
    ids=["starts at 11:59, the day before", "starts at 12:00, the same day"],
)
def test_itinerary_c4_departs_the_day_before_an_event_that_starts_before_noon(
    start: time, expected: date
) -> None:
    assert rules.itinerary(_event(start, time(17)), POLICY).depart_date == expected


@pytest.mark.parametrize(
    ("end", "expected"),
    [(time(16), EVENT_DAY), (time(16, 1), EVENT_DAY + timedelta(days=1))],
    ids=["ends at 16:00, the same day", "ends at 16:01, the next day"],
)
def test_itinerary_c4_returns_the_next_day_after_an_event_that_ends_after_four(
    end: time, expected: date
) -> None:
    assert rules.itinerary(_event(time(13), end), POLICY).return_date == expected


def _flights(outbound: r.Leg = FLIGHT, inbound: r.Leg = HOME) -> r.TravelOption:
    return _option().model_copy(update={"outbound": outbound, "inbound": inbound})


@pytest.mark.parametrize(
    ("start", "arrive", "expected"),
    [
        (time(13), time(11), True),
        (time(13), time(11, 1), False),
        (time(9), time(19), True),
    ],
    ids=["exactly 120 minutes before", "119 minutes before", "the evening before an early event"],
)
def test_fits_c4_needs_the_outbound_to_arrive_two_hours_before_the_start(
    start: time, arrive: time, expected: bool
) -> None:
    event = _event(start, time(15))
    option = _flights(outbound=r.Leg(depart=time(6), arrive=arrive))

    assert rules.fits(option, rules.itinerary(event, POLICY), event, POLICY, NO_PREFERENCES) is expected


@pytest.mark.parametrize(
    ("arrive", "expected"),
    [(time(7), True), (time(7, 1), False)],
    ids=["lands 120 minutes before", "lands 119 minutes before"],
)
def test_fits_c4_counts_an_outbound_that_lands_after_midnight_as_arriving_the_next_day(
    arrive: time, expected: bool
) -> None:
    """Legs carry clock times only. An arrival earlier than the departure is on the next day."""
    event = _event(time(9), time(15))  # travels the day before, on an overnight flight
    option = _flights(outbound=r.Leg(depart=time(23), arrive=arrive))

    assert rules.fits(option, rules.itinerary(event, POLICY), event, POLICY, NO_PREFERENCES) is expected


@pytest.mark.parametrize(
    ("end", "depart", "expected"),
    [
        (time(15), time(16, 30), True),
        (time(15), time(16, 29), False),
        (time(17), time(6), True),
    ],
    ids=["exactly 90 minutes after", "89 minutes after", "early the next day"],
)
def test_fits_c4_needs_a_same_day_return_to_leave_90_minutes_after_the_end(
    end: time, depart: time, expected: bool
) -> None:
    event = _event(time(13), end)
    option = _flights(inbound=r.Leg(depart=depart, arrive=time(23)))

    assert rules.fits(option, rules.itinerary(event, POLICY), event, POLICY, NO_PREFERENCES) is expected


def _constraint(kind: Literal["earliest_departure", "latest_arrival"], clock: time) -> c.Preferences:
    words = c.Span(source_id="PREF-A", quote="A limit on when I fly.")
    limit = c.PreferenceConstraint(kind=kind, time=clock, span=words)
    return c.Preferences(source_id="PREF-A", prefer_refundable=False, constraints=(limit,))


@pytest.mark.parametrize(
    ("option", "expected"),
    [
        (_flights(outbound=r.Leg(depart=time(7), arrive=time(9))), True),
        (_flights(outbound=r.Leg(depart=time(6, 59), arrive=time(9))), False),
        (_flights(inbound=r.Leg(depart=time(6, 59), arrive=time(8))), False),
    ],
    ids=["outbound at the earliest time", "outbound a minute early", "flight home a minute early"],
)
def test_fits_c5_refuses_a_flight_that_departs_before_the_employees_earliest_time(
    option: r.TravelOption, expected: bool
) -> None:
    event = _event(time(13), time(17))  # returns the next day, so an early flight home is plausible

    assert (
        rules.fits(
            option, rules.itinerary(event, POLICY), event, POLICY, _constraint("earliest_departure", time(7))
        )
        is expected
    )


@pytest.mark.parametrize(
    ("option", "expected"),
    [
        (_flights(inbound=r.Leg(depart=time(20), arrive=time(21))), True),
        (_flights(inbound=r.Leg(depart=time(20), arrive=time(21, 1))), False),
        (_flights(outbound=r.Leg(depart=time(20), arrive=time(21, 1))), False),
        (_flights(inbound=r.Leg(depart=time(20), arrive=time(0, 30))), False),
    ],
    ids=["home at the latest time", "home a minute late", "outbound a minute late", "home after midnight"],
)
def test_fits_c5_refuses_a_flight_that_arrives_after_the_employees_latest_time(
    option: r.TravelOption, expected: bool
) -> None:
    event = _event(time(9), time(17))  # travels the evening before, so a late outbound arrival is plausible

    assert (
        rules.fits(
            option, rules.itinerary(event, POLICY), event, POLICY, _constraint("latest_arrival", time(21))
        )
        is expected
    )


# ---------- C5 choosing an option, C6 exceptions ----------
def _priced(option_id: str, total: int, refundable: bool = False) -> r.TravelOption:
    """An option with no room whose estimate is `total`, for the choice tests."""
    return _option(fare=total - 40, ground=40, option_id=option_id, fare_refundable=refundable)


def test_choose_c5_takes_the_lowest_estimate_within_the_limit() -> None:
    options = [_priced("OPT-A", 500), _priced("OPT-B", 400), _priced("OPT-C", 300 + 400)]

    choice = rules.choose(options, limit=650, prefer_refundable=False)

    assert choice == rules.Choice(option=options[1], estimate=400, exception=False)


@pytest.mark.parametrize("tier", [1, 2, 3], ids=["tier 1", "tier 2", "tier 3"])
@pytest.mark.parametrize(
    ("over", "expected"), [(0, False), (1, True)], ids=["at the limit", "one dollar over"]
)
def test_choose_c6_makes_an_option_over_the_tier_limit_an_exception(
    tier: int, over: int, expected: bool
) -> None:
    ceiling = rules.limit(r.City(city_id="CITY-X", city="Lakeside", tier=tier), POLICY)
    assert ceiling is not None

    choice = rules.choose([_priced("OPT-A", ceiling + over)], limit=ceiling, prefer_refundable=False)

    assert choice is not None and choice.exception is expected


def test_choose_c5_with_no_option_that_fits_chooses_nothing() -> None:
    assert rules.choose([], limit=650, prefer_refundable=False) is None


def test_choose_c5_on_a_tie_in_estimate_takes_the_refundable_option() -> None:
    """The policy names no tie-break. Julian chose the refundable option (D-35)."""
    options = [_priced("OPT-A", 400), _priced("OPT-B", 400, refundable=True)]

    choice = rules.choose(options, limit=650, prefer_refundable=False)

    assert choice is not None and choice.option == options[1]


def _with_room(option_id: str, total: int, fare_refundable: bool, room_refundable: bool) -> r.TravelOption:
    room = r.Lodging(nights=1, nightly_rate_usd=100, taxes_usd=10, refundable=room_refundable)
    return _option(
        fare=total - 150, ground=40, lodging=room, option_id=option_id, fare_refundable=fare_refundable
    )


def test_choose_c5_for_an_employee_who_prefers_refundable_needs_fare_and_room_refundable() -> None:
    options = [
        _with_room("OPT-A", 400, fare_refundable=False, room_refundable=True),
        _with_room("OPT-B", 450, fare_refundable=True, room_refundable=False),
        _with_room("OPT-C", 550, fare_refundable=True, room_refundable=True),
        _with_room("OPT-D", 600, fare_refundable=True, room_refundable=True),
    ]

    choice = rules.choose(options, limit=650, prefer_refundable=True)

    assert choice == rules.Choice(option=options[2], estimate=550, exception=False)


def test_choose_c5_prefers_refundable_but_none_within_the_limit_takes_the_lowest_within_it() -> None:
    """The open default in DECISIONS.md: the lowest estimate within the limit, not an exception."""
    options = [
        _with_room("OPT-A", 500, fare_refundable=False, room_refundable=False),
        _with_room("OPT-B", 700, fare_refundable=True, room_refundable=True),
    ]

    choice = rules.choose(options, limit=650, prefer_refundable=True)

    assert choice == rules.Choice(option=options[0], estimate=500, exception=False)


def test_fits_c5_ignores_a_constraint_that_code_cannot_check() -> None:
    event = _event(time(13), time(17))
    words = c.Span(source_id="PREF-A", quote="Window seat please, always.")
    seat = c.Preferences(
        source_id="PREF-A",
        prefer_refundable=False,
        constraints=(c.PreferenceConstraint(kind="other", time=None, span=words),),
    )

    assert rules.fits(_flights(), rules.itinerary(event, POLICY), event, POLICY, seat) is True


@pytest.mark.parametrize(
    ("exception", "expected"),
    [(False, "pending_manager"), (True, "pending_exception_approval")],
    ids=["within the limit", "an exception"],
)
def test_waiting_state_c6_is_the_manager_or_exception_approval(exception: bool, expected: str) -> None:
    assert rules.waiting_state(exception) == expected


def test_choose_c3_does_not_use_the_superseded_750_limit() -> None:
    """AQ-TRAVEL-2025 had one USD 750 limit. It is superseded, so 700 for a tier 2 city is an exception."""
    ceiling = rules.limit(r.City(city_id="CITY-X", city="Lakeside", tier=2), POLICY)
    assert ceiling is not None

    choice = rules.choose([_priced("OPT-A", 700)], limit=ceiling, prefer_refundable=False)

    assert choice is not None and choice.exception is True


def test_choose_c5_compares_the_whole_estimate_not_the_fare() -> None:
    cheap_fare = _option(
        fare=100, lodging=r.Lodging(nights=2, nightly_rate_usd=200, taxes_usd=0, refundable=True)
    )
    cheap_trip = _option(fare=250, option_id="OPT-B")

    choice = rules.choose([cheap_fare, cheap_trip], limit=900, prefer_refundable=False)

    assert choice is not None and choice.option == cheap_trip


# Every option of these, three at a time: fares, rooms and limits picked so that orders by fare and by
# estimate differ, and so that some sets have nothing within the limit.
ROOM = r.Lodging(nights=1, nightly_rate_usd=150, taxes_usd=20, refundable=True)
ROOM_TOTAL = 170  # one night at 150, and 20 of taxes
GRID_ROOMS = [None, ROOM]
GRID = [
    _option(fare=fare, ground=ground, lodging=room, option_id=f"OPT-{i}")
    for i, (fare, ground, room) in enumerate(itertools.product((120, 380), (0, 90), GRID_ROOMS))
]


@pytest.mark.parametrize("limit", [300, 450, 650], ids=["tight", "middle", "loose"])
def test_choose_c5_is_never_dearer_than_another_option_within_the_limit(limit: int) -> None:
    """The definition, by brute force: no option within the limit is cheaper than the one chosen."""
    beaten = []
    for options in itertools.combinations(GRID, 3):
        choice = rules.choose(list(options), limit=limit, prefer_refundable=False)
        totals = [o.fare_usd + o.ground_usd + (ROOM_TOTAL if o.lodging else 0) for o in options]
        allowed = [total for total in totals if total <= limit] or totals
        if choice is None or choice.estimate != min(allowed):
            beaten.append([o.option_id for o in options])

    assert beaten == []
