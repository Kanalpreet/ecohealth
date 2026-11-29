# API contract: Trips and Alerts

Status: Trips CRUD **Implemented** (backend go T1); Trip Health Plan **Implemented** (go T2);
Alerts and alert settings **Implemented** (go T3, see [alerts.md](alerts.md)).
Frontend builds against this; update this file if anything changes. Full backend details:
[travel.md](travel.md).

All times are ISO 8601 in UTC; the frontend converts them to the user's timezone.
All endpoints require a logged-in user and only return that user's own data.

## Trips

- `GET /trips` – list: id, name, start_date, end_date, stops (place, elevation_m), member_ids
- `POST /trips` – body:
  - name
  - trip_type: work | holiday | trek | pilgrimage | beach
  - start_date, end_date
  - member_ids[]
  - stops[]: place, lat, lon, arrive_date, leave_date
- `GET /trips/{id}` – the trip
- `PATCH /trips/{id}`, `DELETE /trips/{id}`
- `GET /trips/{id}/plan` – the Trip Health Plan (**Implemented**, 404 for another user's trip):
  - `trip_id`, `generated_at`, `disclaimer`
  - `travellers[]`: `member_id`, `level`, `score` (overall = worst stop)
  - `stops[]`: `place`, `elevation_m`, `altitude_gain_m` (vs the previous stop), `level`
    (worst traveller's worst day), `key_risks` (strings, e.g. "Altitude", "Cold")
  - `acclimatisation_notes[]`, `packing_checklist[]`, `warnings[]`: plain strings
  - `hospitals[]`: `name`, `distance_km`, `lat`, `lon`, `phone` (null unless recorded in
    OpenStreetMap)
  - data freshness: `data_freshness[]` (per stop and provider: `live`/`cache`/`stale`,
    `fetched_at`) and `data_basis`

  **Additions (backend T2, optional for the frontend):**
  - `plan_version`, `engine_version`, `data_basis` (`forecast` | `seasonal_estimate` |
    `unavailable`), `notes[]`, `attributions[]`, `hospital_notes[]`
  - `travellers[]`: `name`, `top_factors`, `worst_stop_position`, `level_basis`
    (`full` | `partial` | `altitude_only` | `no_data`), `stops[]` (per-stop level/score)
  - `stops[]`: `position`, `arrive_date`, `leave_date`, `nights`, `score`, `data_basis`,
    `days[]` (`date`, `data_basis`, `air_quality` status), `air_quality` (`status`
    `forecast` | `not_available_yet` | `unavailable`, `max_aqi`, `category`, `note`),
    `weather` (`min_c`, `max_c`, `max_uv`, `estimate`), `missing_factors`, `notes`
  - `hospitals[]`: `stop_position`, `place`
  - `altitude`: `risk_category`, `max_elevation_m`, `max_sleeping_elevation_m`,
    `baseline_elevation_m`, `nights[]`, `flags[]` (`code`, `severity`, `date`,
    `stop_position`, `message`, `source`)
  - `warning_details[]` / `checklist_details[]`: the strings above with `code`/`category`,
    `source`/`reasons` and `member_ids`
  - `level` / `score` may be **null** when there is nothing to score (no weather data at a
    low-altitude stop); never a made-up "Low".

## Alerts (**Implemented**, go T3)

- `GET /alerts?type=air|weather|family|travel&cursor=` – items: id, created_at, type, level,
  title, body, member_ids; plus next_cursor
  - newest first, **20 per page**; `next_cursor` is an opaque string, `null` at the end;
    `type` optional (422 for an unknown type or an invalid cursor)
  - `level`: `Low` | `Moderate` | `High` | `Very High` | `Dangerous`
  - **additions**: `trip_id` (travel alerts; `null` otherwise or once the trip is deleted),
    `useful` (`true` | `false` | `null` = no feedback yet)
- `POST /alerts/{id}/feedback` – body: useful (true | false)
  - JSON booleans only; can be changed later; returns the updated alert item (200);
    404 for another user's (or a missing) alert
- `GET /me/alert-settings`, `PATCH /me/alert-settings`:
  - daily_brief_email (bool)
  - browser_push (bool)
  - quiet_start ("22:00"), quiet_end ("06:00")
  - times are `"HH:MM"` (24 h, local in `User.timezone`); GET returns the defaults above
    (plus `daily_brief_email: true`, `browser_push: false`) until the first change
  - PATCH: any subset, returns the full settings; 422 for invalid times, non-boolean
    values, `null`, unknown fields, or **quiet_start equal to quiet_end**
- `GET /me/export` now also contains `trips`, `alerts` (with `feedback_at`) and
  `alert_settings`.