"""Altitude analysis: sleeping elevation per night, gains, ascent flags (WMS 2019, Ladakh rule)."""

from datetime import date, timedelta

import pytest

from app.services.travel import plan_config as cfg
from app.services.travel.altitude import analyse, sleeping_nights, stop_gains
from tests.unit.travel.helpers import D1, DELHI, LEH, PANGONG, leh_trip, stop

pytestmark = pytest.mark.unit


def codes(analysis):
    return [f.code for f in analysis.flags]


def test_sleeping_elevation_per_night():
    trip = leh_trip()
    nights = sleeping_nights(trip.stops, trip.start_date, trip.end_date)
    assert [(n.date, n.place, n.sleeping_elevation_m) for n in nights] == [
        (D1, "Leh", 3500.0),
        (D1 + timedelta(days=1), "Leh", 3500.0),
        (D1 + timedelta(days=2), "Leh", 3500.0),
        (D1 + timedelta(days=3), "Pangong Tso", 4225.0),
    ]
    assert [n.gain_m for n in nights[1:]] == [0.0, 0.0, 725.0]


def test_delhi_to_leh_same_day_is_rapid_ascent_and_direct_arrival():
    a = analyse(leh_trip().stops, D1, D1 + timedelta(days=4))
    assert a.nights[0].gain_m == 3284.0  # from Delhi (216 m), the starting point
    assert a.baseline_elevation_m == 216.0
    first_night = [f for f in a.flags if f.date == D1]
    assert {f.code for f in first_night} == {"rapid_ascent", "direct_arrival_high_altitude"}
    assert all(f.severity == "high" for f in first_night)
    assert a.risk_category == "high"
    assert "3,284 m" in next(f.message for f in first_night if f.code == "rapid_ascent")


def test_leh_to_pangong_725_m_is_rapid_ascent():
    a = analyse(leh_trip().stops, D1, D1 + timedelta(days=4))
    pangong = [f for f in a.flags if f.stop_position == 3]
    assert [f.code for f in pangong] == ["rapid_ascent"]


def test_staged_ascent_is_not_flagged():
    # +400 m per night above 3,000 m with a rest night: within WMS guidance.
    stops = [
        stop(1, "Base", (32.0, 77.0, 2400.0), D1, D1 + timedelta(days=2)),
        stop(2, "Camp 1", (32.1, 77.1, 2800.0), D1 + timedelta(days=2), D1 + timedelta(days=3)),
        stop(3, "Camp 2", (32.2, 77.2, 3200.0), D1 + timedelta(days=3), D1 + timedelta(days=5)),
        stop(4, "Camp 3", (32.3, 77.3, 3600.0), D1 + timedelta(days=5), D1 + timedelta(days=6)),
    ]
    a = analyse(stops, D1, D1 + timedelta(days=6))
    assert codes(a) == []
    assert a.risk_category == "low"
    assert a.max_sleeping_elevation_m == 3600.0
    assert cfg.NOTE_STAGED_ASCENT in a.notes  # general guidance still shown above 3,000 m


def test_rest_day_needed_after_4_ascent_days_above_3000():
    stops = [stop(i + 1, f"Camp {i}", (32.0 + i / 10, 77.0, 3100.0 + 300 * i), D1 + timedelta(days=i), D1 + timedelta(days=i + 1))
             for i in range(5)]
    a = analyse(stops, D1, D1 + timedelta(days=5))
    rest = [f for f in a.flags if f.code == "rest_day_needed"]
    assert len(rest) == 1 and rest[0].stop_position == 4  # 4th consecutive ascent day
    assert rest[0].severity == "caution"


def test_leh_48_hour_note_when_arriving_from_low_altitude():
    a = analyse(leh_trip().stops, D1, D1 + timedelta(days=4))
    assert a.notes[0] == "Rest 48 hours in Leh before going higher."
    assert "leh_rest_too_short" not in codes(a)  # 3 days in Leh before Pangong


def test_going_higher_within_48_hours_of_leh_is_flagged():
    trip = leh_trip(pangong_day=1)
    a = analyse(trip.stops, trip.start_date, trip.end_date)
    flag = next(f for f in a.flags if f.code == "leh_rest_too_short")
    assert flag.severity == "high" and flag.stop_position == 3
    assert "Less than 48 hours in Leh" in flag.message


def test_no_leh_note_when_already_acclimatised_on_arrival():
    # Arriving in Leh from 3,600 m (e.g. by road over the passes): not a low-altitude arrival.
    stops = [
        stop(1, "Sarchu", (32.9, 77.6, 4290.0), D1, D1 + timedelta(days=1)),
        stop(2, "Leh", LEH, D1 + timedelta(days=1), D1 + timedelta(days=3)),
    ]
    a = analyse(stops, D1, D1 + timedelta(days=3))
    assert cfg.NOTE_LEH_REST not in a.notes


def test_unknown_origin_is_assumed_low():
    # The trip starts by sleeping in Leh: arrival from an unknown (assumed low) place.
    stops = [stop(1, "Leh", LEH, D1, D1 + timedelta(days=3))]
    a = analyse(stops, D1, D1 + timedelta(days=3))
    assert a.baseline_elevation_m is None and a.nights[0].gain_m is None
    assert {"rapid_ascent", "direct_arrival_high_altitude"} <= set(codes(a))
    assert cfg.NOTE_LEH_REST in a.notes


def test_lowland_trip_has_no_altitude_risk():
    stops = [stop(1, "Delhi", DELHI, D1, D1 + timedelta(days=2))]
    a = analyse(stops, D1, D1 + timedelta(days=2))
    assert a.risk_category == "none" and codes(a) == [] and a.notes == [] and not a.high_altitude


def test_moderate_one_day_ascent_to_2900():
    stops = [stop(1, "Delhi", DELHI, D1, D1), stop(2, "Hill", (31.0, 77.0, 2900.0), D1, D1 + timedelta(days=2))]
    a = analyse(stops, D1, D1 + timedelta(days=2))
    assert codes(a) == [] and a.risk_category == "moderate"  # WMS: > 2,800 m in one day


def test_day_visit_above_2500_is_info_only():
    stops = [
        stop(1, "Leh", LEH, D1, D1 + timedelta(days=3)),
        stop(2, "Khardung La", (34.28, 77.6, 5359.0), D1 + timedelta(days=3), D1 + timedelta(days=3)),
        stop(3, "Leh again", LEH, D1 + timedelta(days=3), D1 + timedelta(days=4)),
    ]
    a = analyse(stops, D1, D1 + timedelta(days=4))
    visit = next(f for f in a.flags if f.code == "high_day_visit")
    assert visit.severity == "info" and visit.stop_position == 2
    assert visit.message not in a.notes  # info flags are not acclimatisation notes


def test_unknown_elevation_is_reported_not_guessed():
    stops = [stop(1, "Delhi", DELHI, D1, D1), stop(2, "Somewhere", (34.0, 78.0, None), D1, D1 + timedelta(days=2))]
    a = analyse(stops, D1, D1 + timedelta(days=2))
    assert a.unknown_elevation_stops == [2]
    assert any("Elevation is not available for Somewhere" in n for n in a.notes)
    assert codes(a) == []


def test_stop_gains():
    gains = stop_gains(leh_trip().stops)
    assert gains == {1: None, 2: 3284.0, 3: 725.0}


def test_nights_not_covered_by_a_stop_are_skipped():
    stops = [stop(1, "A", DELHI, D1, D1 + timedelta(days=1)), stop(2, "B", PANGONG, D1 + timedelta(days=3), D1 + timedelta(days=4))]
    nights = sleeping_nights(stops, D1, D1 + timedelta(days=4))
    assert [n.date for n in nights] == [D1, D1 + timedelta(days=3)]
    assert date(2027, 6, 11) not in [n.date for n in nights]
