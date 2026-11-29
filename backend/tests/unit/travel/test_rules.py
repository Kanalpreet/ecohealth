"""Data basis selection, mosquito season, checklist and warning rules (plan_config.py)."""

from datetime import date, timedelta

import pytest

from app.services.travel import plan_config as cfg
from app.services.travel import season
from app.services.travel.advice import build_warnings
from app.services.travel.checklist import build_checklist
from app.services.travel.models import StopConditions
from tests.unit.risk.helpers import make_snapshot
from tests.unit.travel.helpers import AARAV, HEALTHY, NOW, PAPA, PRIYA, normals

pytestmark = pytest.mark.unit

TODAY = date(2026, 11, 29)


def cond(position=1, place="Goa", elevation=7.0, sleeps=True, max_c=None, min_c=None, uv=None, aqi=None,
         estimate=False, mosquito=None) -> StopConditions:
    return StopConditions(position, place, elevation, sleeps, max_c, min_c, uv, aqi, estimate, mosquito)


# ---- data basis ----


def test_horizon_is_today_plus_4_days():
    assert season.horizon_dates(TODAY) == {TODAY + timedelta(days=i) for i in range(5)}


def test_forecast_dates_need_most_of_the_local_day():
    snap = make_snapshot(generated_at=NOW, past_hours=6, future_hours=60)  # 00:00 UTC .. +60 h
    dates = season.forecast_dates(snap, "Asia/Kolkata")
    assert TODAY in dates and TODAY + timedelta(days=1) in dates
    assert TODAY + timedelta(days=3) not in dates  # beyond the hourly data


def test_day_basis_by_date():
    covered = {TODAY, TODAY + timedelta(days=1)}
    clim = normals(5.0, 20.0).value
    assert season.day_basis(TODAY, covered, clim) == "forecast"
    assert season.day_basis(TODAY + timedelta(days=30), covered, clim) == "seasonal_estimate"
    assert season.day_basis(TODAY + timedelta(days=30), covered, None) == "unavailable"


def test_stop_basis_labels_any_estimate():
    assert season.stop_basis(["forecast", "forecast"]) == "forecast"
    assert season.stop_basis(["forecast", "seasonal_estimate"]) == "seasonal_estimate"
    assert season.stop_basis(["forecast", "unavailable"]) == "forecast"
    assert season.stop_basis(["unavailable"]) == "unavailable" and season.stop_basis([]) == "unavailable"


def test_leap_day_uses_28_february():
    clim = normals(1.0, 10.0).value
    days = [d for d in clim.days if (d.month, d.day) != (2, 29)]
    clim = clim.model_copy(update={"days": days})
    assert season.climate_day(clim, date(2028, 2, 29)).day == 28


def test_hours_of_day_in_ist_are_24_utc_hours():
    hours = season.hours_of_day(TODAY, "Asia/Kolkata")
    assert len(hours) == 24
    assert hours[0].hour == 19 and hours[0].date() == TODAY - timedelta(days=1)  # 00:30 IST


def test_seasonal_snapshot_has_two_labelled_points():
    climate = normals(-2.0, 22.0).value.days[0]
    snap, times = season.seasonal_snapshot(climate, date(2027, 1, 1), "Asia/Kolkata", 3500.0, NOW, None)
    assert [p.temperature_c for p in snap.weather.hourly] == [-2.0, 22.0]
    assert [t.hour for t in times] == [23, 9]  # 05:00 and 15:00 IST (rounded to the UTC hour)
    assert snap.air_quality is None and snap.elevation_m == 3500.0
    assert all(p.uv_index is None and p.relative_humidity_pct is None for p in snap.weather.hourly)


@pytest.mark.parametrize("lat, lon, elevation, month, expected", [
    (15.5, 73.8, 7.0, 7, "India"),  # Goa in July
    (15.5, 73.8, 7.0, 1, None),  # Goa in January
    (34.16, 77.58, 3500.0, 7, None),  # Leh: too high for the table
    (51.5, -0.1, 20.0, 7, None),  # London: outside the table
])
def test_mosquito_season_table(lat, lon, elevation, month, expected):
    assert season.mosquito_season(lat, lon, elevation, [date(2027, month, 10)]) == expected


# ---- checklist ----


def items(checklist):
    return {i.item: i for i in checklist}


def test_base_items_always():
    got = items(build_checklist("holiday", [HEALTHY], [cond()], high_altitude=False))
    assert set(got) == set(cfg.BASE_ITEMS)


def test_altitude_items():
    got = items(build_checklist("holiday", [HEALTHY], [cond(elevation=3500)], high_altitude=True))
    for text in ("Pulse oximeter", "Warm layers (jacket, gloves, cap)", "Sunscreen SPF 50",
                 "Sunglasses with UV protection", "ORS sachets", "Reusable water bottle"):
        assert text in got


def test_condition_items_only_for_those_members():
    got = items(build_checklist("holiday", [PAPA, PRIYA, HEALTHY], [cond()], high_altitude=False))
    assert got["Inhaler and a spare"].member_ids == [PRIYA.member_id]
    assert got["Your regular medicines and prescriptions"].member_ids == [PAPA.member_id, PRIYA.member_id]
    assert got["Reusable water bottle"].member_ids == []  # everyone


def test_heat_cold_uv_mosquito_air_trek_beach_items():
    stops = [cond(max_c=38.0, min_c=3.0, uv=9.0, aqi=250.0, mosquito="India")]
    got = items(build_checklist("trek", [HEALTHY], stops, high_altitude=False))
    for text in ("Hat or cap", "Light, loose cotton clothes", "ORS sachets", "Warm layers (jacket, gloves, cap)",
                 "Sunglasses with UV protection", "Mosquito repellent", "Long-sleeved clothes for evenings",
                 "N95 masks", "First-aid kit"):
        assert text in got, text
    beach = items(build_checklist("beach", [HEALTHY], [cond()], high_altitude=False))
    assert {"Sunscreen SPF 50", "Hat or cap"} <= set(beach)
    assert "N95 masks" not in beach and "First-aid kit" not in beach


def test_no_medicine_names_or_doses_in_items():
    stops = [cond(max_c=45, min_c=-5, uv=11, aqi=400, mosquito="India")]
    texts = " ".join(i.item for i in build_checklist("trek", [PAPA, PRIYA], stops, high_altitude=True)).lower()
    for word in ("mg", "tablet", "acetazolamide", "paracetamol", "dose", "salbutamol"):
        assert word not in texts


def test_cold_items_only_for_nights_spent():
    day_visit = cond(min_c=-5.0, sleeps=False)
    assert "Warm layers (jacket, gloves, cap)" not in items(build_checklist("holiday", [HEALTHY], [day_visit], False))


# ---- warnings ----


def by_code(warnings):
    out = {}
    for w in warnings:
        out.setdefault(w.code, []).append(w)
    return out


def test_doctor_checkup_for_conditions_and_age_at_altitude():
    pregnant = HEALTHY.__class__(HEALTHY.member_id, HEALTHY.profile.model_copy(update={"conditions": ["pregnancy"]}))
    copd = AARAV.__class__(AARAV.member_id, AARAV.profile.model_copy(update={"conditions": ["copd"]}))
    old = PAPA.__class__(PAPA.member_id, PAPA.profile.model_copy(update={"conditions": []}))
    w = by_code(build_warnings([PAPA, PRIYA, pregnant, copd, old], [cond(elevation=3500)], high_altitude=True))
    doctor = w["doctor_checkup_altitude"]
    messages = [x.message for x in doctor]
    assert "Papa: a doctor's check-up is recommended before this high-altitude trip (heart disease, age 65+)." in messages
    assert any("Priya" in m and "(asthma)" in m for m in messages)
    assert any("(pregnancy)" in m for m in messages) and any("(COPD)" in m for m in messages)
    assert any("(age 65+)" in m for m in messages)
    assert len(doctor) == 5


def test_no_doctor_warning_for_healthy_adult_or_lowland_trip():
    assert "doctor_checkup_altitude" not in by_code(build_warnings([HEALTHY], [cond(elevation=3500)], True))
    assert "doctor_checkup_altitude" not in by_code(build_warnings([PAPA], [cond()], False))


def test_heat_warning_names_vulnerable_travellers():
    w = by_code(build_warnings([PAPA, HEALTHY], [cond(place="Delhi", max_c=44.0)], False))
    (heat,) = w["heat"]
    assert "up to 44 °C" in heat.message and "especially for Papa" in heat.message
    assert heat.member_ids == [PAPA.member_id]
    assert "heat" not in by_code(build_warnings([PAPA], [cond(max_c=39.9)], False))


def test_cold_nights_warning_and_estimate_label():
    w = by_code(build_warnings([HEALTHY], [cond(place="Leh", min_c=-4.0, estimate=True)], False))
    assert "down to -4 °C, seasonal estimate" in w["cold_nights"][0].message
    altitude_no_data = cond(place="Hanle", elevation=4500, min_c=None)
    assert "often cold" in by_code(build_warnings([HEALTHY], [altitude_no_data], True))["cold_nights"][0].message


def test_poor_air_and_mosquito_warnings():
    w = by_code(build_warnings([HEALTHY], [cond(aqi=320.0, mosquito="India")], False))
    assert "Very poor" in w["poor_air"][0].message and "N95" in w["poor_air"][0].message
    assert "dengue and malaria" in w["mosquito_season"][0].message
    assert "poor_air" not in by_code(build_warnings([HEALTHY], [cond(aqi=200.0)], False))


def test_warnings_never_diagnose_or_name_medicines():
    stops = [cond(max_c=46, min_c=-8, aqi=450, mosquito="India", elevation=4000)]
    text = " ".join(w.message for w in build_warnings([PAPA, PRIYA, AARAV], stops, True)).lower()
    for word in ("diagnos", "mg", "tablet", "dose", "you have"):
        assert word not in text
    assert all(w.source for w in build_warnings([PAPA], stops, True))
