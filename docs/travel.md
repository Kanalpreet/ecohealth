# Travel Mode: Trips and the Trip Health Plan (backend goes T1, T2)

> Travel alerts (one alert when a trip's plan shows High risk or above) are described
> in [alerts.md](alerts.md).

Trips let a user plan a journey for some of their family members (the
**travellers**) through one or more **stops** (places with dates). Go T1 added the
tables and the CRUD API; go T2 added the **Trip Health Plan** (`GET /trips/{id}/plan`,
see [below](#trip-health-plan-go-t2)).

Contract: [api-contract-trips-alerts.md](api-contract-trips-alerts.md). The frontend
already calls these endpoints and switches from Preview mode to real data on its own
once they answer (it treats 404/501 on `GET /trips` as "not implemented yet").

Code: `app/models/trip.py`, `app/schemas/trip.py`, `app/services/trips.py`,
`app/api/trips.py`; plan: `app/services/travel/`, `app/schemas/trip_plan.py`.

## Data model

```
users 1 ──── * trips 1 ──── * trip_stops          (ON DELETE CASCADE)
                 *
                 │ trip_members (trip_id, member_id)
                 *
users 1 ──── * family_members                     (ON DELETE CASCADE)
```

- **trips**: one row per trip, owned by a user (`user_id`).
- **trip_stops**: the places, in travel order (`position` 1, 2, 3, …). Each stop has a
  place name, coordinates (rounded to 2 decimals, ~1 km), elevation, and arrive/leave
  dates.
- **trip_members**: which of the user's family members travel. A member can be on
  many trips; a trip has one or more members.

### Deletion

| Deleted | Effect |
|---|---|
| a trip | its stops and traveller links are deleted |
| a family member | they are removed from every trip (`trip_members` rows); the trip itself stays |
| a user | all their trips (and stops and links) are deleted, like their members |

A trip whose last traveller is deleted keeps existing with no travellers; the user can
add travellers again with `PATCH`. (The "at least 1 traveller" rule applies when
travellers are sent in `POST`/`PATCH`.)

## Validation rules

Checked by Pydantic (422 with the field and a message; submitted values are never
echoed) and by the database (CHECK/UNIQUE constraints as a safety net).

| Rule | Value |
|---|---|
| name | trimmed, 1–100 characters |
| trip_type | `work`, `holiday`, `trek`, `pilgrimage`, `beach` |
| dates | `start_date <= end_date`; trip length at most **60 days** (inclusive) |
| travellers | `member_ids`: 1–10, duplicates removed, **must be the current user's members** (otherwise 422) |
| stops | **1–10**, in travel order |
| stop place | trimmed, 1–120 characters |
| stop coordinates | lat −90…90, lon −180…180, rounded half-up to 2 decimals |
| stop dates | `arrive_date <= leave_date`; inside the trip dates; each stop arrives on or after the previous stop's leave date (same day allowed, e.g. a travel day) |
| trips per user | at most **20** (409 when exceeded) |

`PATCH /trips/{id}` accepts any subset of the fields. Omitted fields stay unchanged;
`stops` and `member_ids`, when sent, **replace** the existing lists. The trip and stop
date rules are checked on the merged result (e.g. shortening the trip dates without
sending stops fails if the existing stops no longer fit).

## Ownership

Same pattern as members (docs/auth.md §4): every query includes
`trips.user_id = :current_user`, so another user's trip returns **404**, exactly like a
non-existent id. `member_ids` are checked against the current user's members, so a
trip can never reference someone else's family.

## Elevation

When stops are created or replaced, `elevation_m` is filled from the existing cached
elevation provider (Open-Meteo, cached per 0.01° cell for 30 days; see
docs/caching.md): one cache read and one cache write for all stops. If the provider or
cache is unavailable (or slow: 8 s limit), `elevation_m` stays **null** and the request
still succeeds. Stops are already rounded to 2 decimals, which matches the 0.01°
elevation grid exactly.

## API

| Method | Path | Result |
|---|---|---|
| GET | `/trips` | the user's trips, newest first (by creation time): id, name, trip_type, start_date, end_date, member_ids, stops (position, place, elevation_m) |
| POST | `/trips` | 201, the full trip |
| GET | `/trips/{id}` | the full trip: id, name, trip_type, start/end dates, member_ids, stops (position, place, lat, lon, elevation_m, arrive/leave dates), created_at, updated_at |
| PATCH | `/trips/{id}` | the full trip |
| DELETE | `/trips/{id}` | 204 |
| GET | `/trips/{id}/plan` | 404 if not the user's trip, otherwise the Trip Health Plan (below) |

`member_ids` are returned in the order the members were created.

## Trip Health Plan (go T2)

> **Disclaimer.** The plan is risk awareness, not medical advice or a diagnosis. It
> never names medicines (except "inhaler") or doses; medical advice is limited to
> "see a doctor". Every rule and threshold lives in
> `app/services/travel/plan_config.py` (`PLAN_VERSION` **1.0.0**) with its source;
> values marked **OWN JUDGEMENT** must be reviewed by a doctor before the user study.
> No LLM is involved: the plan is deterministic Python.

### What it answers (plain language)

*"For this trip, how risky is each place for each traveller, what should we watch out
for at altitude, what should we pack, and where is the nearest hospital?"*

### Inputs

- **The trip**: dates, type, stops in order (place, coordinates, elevation, dates).
- **The travellers**: each member's age, conditions and sensitivity (same profile as
  the risk engine).
- **The user's time zone**: stop dates are calendar dates in `User.timezone`.

### Environment per stop and date

Each day of a stay gets a **data basis**:

| Day | Data | Basis |
|---|---|---|
| inside the forecast (today + 4 days, ≥ 18 hourly points that local day) | Open-Meteo forecast (weather, UV) and air-quality forecast, via the cached snapshot | `forecast` |
| beyond the forecast (or in the past) | **Seasonal estimate**: the average daily min/max temperature (and precipitation) of the **same calendar day over the last 5 complete years** (Open-Meteo historical / ERA5), cached per grid cell for 30 days | `seasonal_estimate` |
| no data could be obtained | – | `unavailable` |

- **Air quality is never guessed**: beyond its forecast horizon it is reported as
  *"Air quality forecast not available yet – will update closer to the trip."*
  The seasonal estimate has **no air quality and no UV**: those factors are listed in
  `missing_factors`.
- A stop's `data_basis` is `forecast` only if every day is forecast, `seasonal_estimate`
  if any day is an estimate (estimates are always labelled), `unavailable` if no day
  has weather data. The trip's `data_basis` follows the same rule over the stops.
- If a forecast day cannot be fetched, the seasonal estimate is used for it instead.

### Altitude (sleeping elevation matters most)

Night *d* is spent at the stop with `arrive_date <= d < leave_date`; a stop with
`arrive_date == leave_date` is a **day visit**. The trip's starting point is the first
stop if it is left before any night there (e.g. Delhi in Delhi → Leh); if the first
night is at the first stop, the origin is unknown and **assumed low** (conservative).

Sources: Wilderness Medical Society guidelines (Luks et al., 2019 update) "WMS";
CDC Yellow Book 2024; UT Ladakh tourism/health advisory.

| Flag | Rule | Source |
|---|---|---|
| `rapid_ascent` (high) | sleeping elevation above 3,000 m rises by **> 500 m** in one day | WMS |
| `direct_arrival_high_altitude` (high) | first night at **≥ 3,000 m** straight from below 2,500 m (e.g. flying into Leh) | WMS + Ladakh; 3,000 m line **OWN JUDGEMENT** (WMS: > 3,500 m in one day = high) |
| `rest_day_needed` (caution) | 4th consecutive ascent day (gain ≥ 100 m) above 3,000 m without a rest day | WMS (rest day every 3–4 days); 100 m noise margin **OWN JUDGEMENT** |
| `leh_rest_too_short` (high) | arriving in Leh (≤ 25 km) from below 2,500 m and going higher within **48 hours** | Ladakh 48-hour rule |
| `high_day_visit` (info) | day visit above 2,500 m | WMS |

**Risk category** (simplified WMS table, no AMS history assumed): `none` (no stop
above 2,500 m), `low`, `moderate` (> 2,800 m in one day; rapid ascent after a rest
day; missing rest day), `high` (direct arrival, > 3,500 m in one day, rapid ascent
without a rest day, Leh rule broken).

**Acclimatisation notes** (strings): "Rest 48 hours in Leh before going higher." when
arriving in Leh from low altitude; the WMS staged-ascent rule when sleeping above
3,000 m; one note per flag; the altitude-illness signs note when any stop is above
2,500 m; and a note for each stop with unknown elevation (never guessed). Missing
stop elevations are filled from the cached elevation provider when the plan is built.

### Risk per traveller per stop

The **existing risk engine** (`assess()`, `context="travel"`, altitude included; see
[risk-engine.md](risk-engine.md)) scores:

- **forecast day**: every forecast hour of that local day (the worst hour is the day's
  level);
- **seasonal day**: two points of a labelled stand-in snapshot: local 15:00 with the
  mean daily maximum and local 05:00 with the mean daily minimum (no humidity, UV or
  air quality); **OWN JUDGEMENT** (data modelling);
- **unavailable day**: altitude only.

A **stop's level** for a traveller = the **worst daily level** during the stay; the
**traveller's overall level** = the worst across stops (score and `top_factors` of
that worst assessment). The stop's level in `stops[]` = the worst traveller.
`level_basis` says what the level rests on: `full`, `partial` (some factors missing,
e.g. estimate), `altitude_only`, or `no_data`. A stop with no data at a low elevation
gets **`level: null`**, never a made-up "Low".

### Warnings (strings + `warning_details`)

| Code | Rule | Source |
|---|---|---|
| `doctor_checkup_altitude` | any stop above 2,500 m and a traveller with heart disease, COPD, asthma or pregnancy, or aged **65+** | CDC Yellow Book; WMS; Ladakh advisory; age 65+ **OWN JUDGEMENT** |
| `heat` | a stop's daily maximum **≥ 40 °C**; names travellers whose heat weight or age modifier is raised | IMD heat-wave criterion; NDMA Heat Wave Guidelines 2019 |
| `cold_nights` | a night's minimum **≤ 0 °C**; without data, sleeping at ≥ 3,000 m | IMD hill cold wave; NDMA Cold Wave Guidelines 2021; no-data rule **OWN JUDGEMENT** |
| `poor_air` | forecast AQI **≥ 201** (CPCB "Poor") → N95 advice | CPCB AQI; MoHFW advisories |
| `mosquito_season` | stop in the static table: India box, June–November, below 2,000 m | NCVBDC (formerly NVBDCP); table **OWN JUDGEMENT** |

### Packing checklist (strings + `checklist_details`)

- **Base** (every trip): reusable water bottle; emergency contacts and health details
  on paper (**OWN JUDGEMENT**).
- **Altitude** (stop above 2,500 m): pulse oximeter (**OWN JUDGEMENT**), warm layers,
  sunscreen SPF 50, sunglasses with UV protection, ORS sachets, water bottle.
- **Conditions** (per member): "Inhaler and a spare" (asthma/COPD); "Your regular
  medicines and prescriptions" (any condition). No other medicine names, no doses.
- **Heat** (daily max ≥ 35 °C, **OWN JUDGEMENT**): hat, light loose cotton clothes,
  ORS, sunscreen, water (NDMA heat-wave do's).
- **Cold** (a night ≤ 5 °C, **OWN JUDGEMENT**): warm layers.
- **UV** (forecast UV ≥ 8, WHO "very high"): sunscreen, sunglasses, hat.
- **Mosquito season**: repellent, long sleeves. **Air** (forecast AQI ≥ 201): N95 masks.
- **Trek**: first-aid kit. **Beach**: sunscreen, hat, water.

### Nearest hospitals

OpenStreetMap Overpass (`amenity=hospital`), within **30 km** of the stop's grid cell,
widened to **60 km** if none; up to **3 per stop** sorted by distance from the stop's
own coordinates (the query uses the cell centre, up to ~3.9 km away), with name,
`distance_km`, `lat`, `lon` and `phone` only if tagged. Cached per grid cell for **30
days** (`env_cache` provider `hospitals`), identifying User-Agent, max 2 concurrent
requests. On failure the plan has no hospitals for that stop and a note in
`hospital_notes`; it never fails. The flat `hospitals[]` list is de-duplicated by name
(the frontend lists them by name).

### Robustness

- Each provider call has a **15 s** budget. A slower call is **not cancelled**: it keeps
  running in the background so its result reaches the cache for the next plan.
- If **all** environment data is unavailable (or the environment service isn't
  running), the plan still returns altitude analysis, warnings, checklist and hospitals
  (if any), with `data_basis: "unavailable"` and the note *"…risk levels are based on
  altitude only…"*.
- A trip with no travellers left still gets trip-level advice; levels are null.

### Output

Exactly the contract fields (see
[api-contract-trips-alerts.md](api-contract-trips-alerts.md)) plus `generated_at`,
`plan_version`, `engine_version`, `data_basis` per stop/day/trip, `data_freshness`
(per stop and provider: `live` / `cache` / `stale` and `fetched_at`), `notes`,
`attributions` (Open-Meteo CC BY 4.0, OpenStreetMap ODbL) and the disclaimer.

### Code

| File | Role |
|---|---|
| `services/travel/plan_config.py` | every rule, threshold and text, with sources; `PLAN_VERSION` |
| `services/travel/altitude.py` | nights, gains, flags, risk category, acclimatisation notes |
| `services/travel/season.py` | data basis per day, seasonal stand-in snapshot, mosquito table |
| `services/travel/advice.py` | warnings |
| `services/travel/checklist.py` | packing checklist |
| `services/travel/hospitals.py` | nearest hospitals per stop |
| `services/travel/plan.py` | `gather_environment()` (async, never raises), `build_plan()` (pure), `make_plan()` |
| `services/environment/open_meteo.py` | `OpenMeteoHistoricalClient` (seasonal estimate) |
| `services/environment/overpass.py` | `OverpassHospitalsClient` |

`GET /trips/{id}/plan` loads the owned trip in a sync dependency (404 for others), then
builds the plan on request from cached data. The environment dependency is
`get_travel_environment` (also used for stop elevations).

### Tests

- Unit (`tests/unit/travel/`): ascent flags (Delhi 216 m → Leh 3,500 m same day =
  rapid ascent + direct arrival; staged ascent not flagged), Leh 48-hour note and
  violation, sleeping elevation per night, checklist per condition/season/trip type,
  warnings per condition and age, data basis by date, worst-level logic, degraded data,
  timeouts.
- Providers (`tests/unit/environment/test_travel_providers.py`): saved fixtures
  (`openmeteo_archive.json`, `overpass_hospitals.json`) with `httpx.MockTransport`:
  parsing, missing fields, failures, retries, caching.
- Integration (`tests/integration/test_api_trip_plan.py`): Delhi → Leh → Pangong Tso
  with Papa (68, heart disease) and Priya (34, asthma) and mocked providers; ownership
  404; provider failures degrade gracefully.
- Live (`-m external`): one archive and one Overpass call for Leh (skipped when the
  public Overpass server is busy).

### Known limitations

- The risk engine does not use ascent rate or time at altitude; those are reported as
  altitude flags and the risk category, not folded into the score.
- Stop dates are interpreted in the user's time zone, not the stop's.
- Seasonal days are scored at two points with no humidity, UV or air quality, so heat
  index and UV are under-represented; estimates are labelled.
- The mosquito table is a single coarse India-wide row; outside India nothing is said.
- Overpass data quality varies; hospital phone numbers are shown only when tagged.
- The Leh match is by distance only (25 km); other high-altitude airports (e.g. in
  Bhutan or Nepal) only get the general WMS rules.
