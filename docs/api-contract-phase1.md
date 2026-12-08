# API contract: Phase 1 (health profiles and fixes)

Status: implemented (backend). Migration `d9a3e6b1f7c2`. ENGINE_VERSION 1.3.0,
PLAN_VERSION 1.1.0, PROMPT_VERSION a3-1.2.0, TEMPLATE_VERSION 1.2.0.
All endpoints need `Authorization: Bearer <access token>` except `GET /conditions`.
Another user's member returns **404**.

Rules kept: the risk engine is the only source of levels and scores; no diagnosis, no
medicine names except "inhaler", no doses; names never reach the LLM; free tiers only;
if AI fails the app still works. Every new health threshold is marked
**NEEDS MEDICAL REVIEW** in code (`conditions_config.py`, `plan_config.py`).

## 1. Self member and relation

Member fields added:

| field | type | notes |
|---|---|---|
| `relation` | `self \| father \| mother \| spouse \| son \| daughter \| brother \| sister \| grandfather \| grandmother \| other` | default `other`; `self` only on create, see below |
| `is_self` | bool | exactly one per user (partial unique index) |
| `age` | int \| **null** | null only for the self member until the user adds an age |
| `health_notes` | string \| null | max 300; `null` or `""` clears it |
| `condition_suggestions` | `[{code, label, reason}]` | filled by the AI, see 3 |

- `POST /auth/register` creates the self member from the account name. Optional `age`
  (0–120) in the body sets its age.
- Existing users: the migration marks a member whose name equals the account name as
  self; otherwise it creates one (age null).
- The self member always exists: `GET /members` and `GET /me` create it if it is missing
  (relation `self`, `is_self` true, name from the account, age null).
- `GET /members`: the self member first, then by creation time.
- `POST /members` with `relation: "self"` creates your own profile only if you have none
  yet (it then has `is_self` true and does not count towards the limit); otherwise **409**.
- `DELETE /members/{self id}` → **409**. Changing the self member's `relation` → **409**.
- The self member is edited with `PATCH /members/{id}` like any member and does not count
  towards the 10-member limit.
- Risk with age null: no age adjustment (modifier 1.0) and the warning
  `age not set: no age adjustment applied`.

## 2. India place search

`GET /places/search?q=<2-100 chars>` → max 10:

```json
[{"name": "Leh", "state": "Ladakh", "district": "Leh Ladakh", "country": "IN",
  "lat": 34.16504, "lon": 77.58402, "elevation_m": 3502.0, "kind": "city"}]
```

`kind` is `city` for populated places, `place` for lakes, passes, peaks, etc. `state`,
`district` and `elevation_m` may be null. Provider failures give fewer results, never an
error. `q` shorter than 2 characters → 422.

**Why the old trip search failed** (frontend `services/geocoding.js` called Open-Meteo
from the browser): GeoNames lacks common names ("Bangalore") and most lakes/passes
("Pangong Tso", "Rohtang Pass"), so the India search returned nothing and the frontend
then searched **worldwide** (e.g. "Bangalore" → "Bangalore Town, Pakistan").

**Now** (backend, India only, never worldwide):
1. Open-Meteo geocoding, `countryCode=IN`.
2. Nothing found → retry with a known alias (Bangalore → Bengaluru, Ooty →
   Udhagamandalam …) or without generic words ("Rohtang Pass" → "Rohtang" → Rohtang La).
3. Still nothing → Photon (photon.komoot.io, OpenStreetMap, made for search-as-you-type;
   Nominatim's policy forbids autocomplete), India bounding box, country code `IN` only,
   4 s timeout, 30/min local rate limit.
4. A small curated list for places both get wrong (Pangong Tso: Indian shore near Lukung).
Identifying User-Agent, 24 h in-memory cache (incomplete results are not cached),
elevation filled from the cached elevation provider.

The frontend should replace `searchPlaces()` with this endpoint (home location and stops).

## 3. Conditions

`GET /conditions` (no auth) → `[{code, label, climate_factors: [...]}]` with factors from
`heat, cold, humidity, air_quality, uv, altitude, temperature_swing`.

Codes: `asthma, copd, heart_disease, diabetes, pregnancy` (unchanged engine multipliers)
plus `hypertension, kidney_disease, allergies, arthritis, migraine, skin_condition,
sinusitis` (NEEDS MEDICAL REVIEW). Strength → engine multiplier: low 1.1, medium 1.25,
high 1.5. `humidity` has no separate multiplier (the engine already uses it in the heat
index).

**Condition suggestions.** When `health_notes` is saved (create or a changed value), one
fast-model call (normally Groq's fast model, first configured provider only) gets only
the notes with names, emails, phone numbers and ids removed. The output schema only
allows known codes; each reason passes the safety filter; the model only suggests
conditions the notes **name**, never guesses from symptoms. Codes already on the member
are skipped. On any failure the notes are kept and suggestions stay `[]`. Changing the
notes clears the old suggestions.

`POST /members/{id}/condition-suggestions/accept` `{"codes": ["hypertension"]}` (1–5)
→ the member. Accepted codes are added to `conditions` and removed from the suggestions;
codes that were not suggested are ignored.

## 4. Climate profile

`GET /members/{id}/climate-profile`:

```json
{"member_id": "…", "age_group": "older adult",
 "conditions": [{"code": "copd", "label": "COPD (chronic lung disease)",
   "factors": [{"factor": "cold", "strength": "high", "note": "Cold mornings and nights can make this harder to manage."}]}],
 "not_climate_related": ["Thyroid"], "disclaimer": "…"}
```

`age_group`: `young child | child | adult | older adult | unknown` (age null). For young
children, children and older adults, heat, cold and air quality move one step up (max
high). `not_climate_related`: the member's condition codes that are not in the catalog.

## 5. Do / Don't in advice

`GET /advice/today` and trip advice: each `members[]` card gains `dos` (2–4) and `donts`
(1–3); `actions` stays. The Advisor writes them, the deterministic safety filter and the
Safety reviewer check them, labels are replaced by names after the graph. Template advice:
`dos` = the first actions, `donts` = one per top factor (Moderate or above) plus a general
"Don't ignore feeling unwell…". Advice stored before Phase 1 returns `[]` for both.

## 6. Trip legs and trek

Trip types already include `trek`. `GET /trips/{id}/plan` gains:

```json
"legs": [{"from_name": "Delhi", "to_name": "Leh", "altitude_change_m": 3314.0,
          "temp_change_c": -14.2, "aqi_change": null,
          "precautions": ["You climb about 3,300 m: go up slowly and rest on arrival before going higher.", "…"]}]
```

Changes are "to minus from": altitude from stop elevations, temperature = change of the
daily maximum, AQI = change of the forecast maximum. Each is `null` when either side is
unknown (AQI is null beyond the 5-day forecast). 1–3 precautions from fixed rules.
`altitude_change_m` is also null when an elevation is unknown.

Checklist additions: trek → first-aid kit, extra water, energy snacks, warm layers; any
stop at 3,500 m or above → portable oxygen can; trek or high-altitude trip with a day in
June–September → rain gear.

## 7. Home emergency card

`PATCH /me` accepts `emergency_contacts: [{name, phone}]` (max 3, replaces the list,
`[]` clears it; phone 7–20 chars, digits with optional `+`, spaces, `()-`).
`GET /me` returns them.

`GET /me/emergency`:

```json
{"hospitals": [{"name": "…", "distance_km": 2.0, "lat": 28.62606, "lon": 77.20075, "phone": "011-…"}],
 "contacts": [{"name": "Neighbour", "phone": "+91 …"}],
 "note": "In an emergency in India call 112 … © OpenStreetMap contributors (ODbL)."}
```

Up to 3 nearest hospitals to the home location (the cached Overpass lookup shared with
Travel Mode). Without a home location, or if the lookup fails: `hospitals: []` and the
note says why (still **200**, so the contacts always show).

## 8. Export and deletion

`GET /me/export` includes `user.emergency_contacts` and the new member fields
(`relation`, `is_self`, `health_notes`, `condition_suggestions`). `DELETE /me` still
removes everything (members cascade).
