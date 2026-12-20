# API contract: Phase 4 (proactive hourly alerts, today's outlook, web push)

Status: **built** (backend). Code: `backend/app/services/proactive/` (rules, job, outlook,
push, AI sentence, `config.py` = every threshold and template), `app/api/internal.py`,
`app/api/dashboard.py`, `app/api/push.py`. Migration `b8d2f4a6c1e3`.

All triggers, thresholds and windows are deterministic code (`proactive/config.py` and the
risk engine's `risk_config.py`). No LLM decides whether an alert is sent, its level or its
time windows. Alert text has no diagnosis, no medicine names except "inhaler", no doses.

## 1. Hourly job: `POST /internal/run-alerts`

- Header `X-Cron-Secret: <ALERTS_CRON_SECRET>` (compared in constant time, checked first).
  Secret not configured -> **503**; missing/wrong header -> **401**. Not in the OpenAPI docs.
- Called by GitHub Actions at minute 7 of every hour (`.github/workflows/hourly-alerts.yml`).
- For each user with a home location, in batches of `ALERTS_BATCH_SIZE` (20):
  1. load members (incl. the self member), routines, alert settings, push subscriptions and
     today's hourly alert keys;
  2. **one environment snapshot per home grid cell** (0.05°), through `CachedEnvironmentService`
     (cache first, so many users in one city cost one provider call);
  3. the risk engine per member for the **next 12 hours**; apply the rules (section 2);
  4. drop alerts whose dedupe key exists; keep at most **6 per user per local day**
     (most severe first);
  5. Very High / Dangerous only: optionally one AI sentence (section 3);
  6. store through `alerts.create_alert()` (`ON CONFLICT DO NOTHING`), commit per user;
  7. web push (section 5).
- One user's failure is logged (exception class only) and counted in `errors`; the run goes on.
- Also deletes alerts older than 90 days (`cleanup_old_alerts`).

Response 200 (counts only, no user data):

```json
{"users": 1, "cells": 1, "alerts_created": 1, "alerts_skipped_duplicate": 0, "alerts_skipped_cap": 0,
 "ai_sentences": 0, "pushes_sent": 0, "pushes_failed": 0, "pushes_quiet_hours": 0,
 "subscriptions_removed": 0, "old_alerts_deleted": 0, "errors": 0}
```

## 2. Alert rules

Each alert: `type` (`air | weather | family | routine`), `level` (risk engine level names),
`title`, `body`, `member_ids`, `action_url` (same-site path).

| Rule | Type | Trigger | Level |
|---|---|---|---|
| `air_bad` | air | CPCB AQI forecast **enters Poor or worse (> 200) within 3 h** (or is already Poor and no air alert today), **or a member reaches High+** within 3 h with air quality as the main factor | worst of the members' levels and the AQI category (Poor -> High, Very poor -> Very High, Severe -> Dangerous) |
| `air_good` | air | after a bad period (Poor+ now, in the last 6 h, or an `air_bad` alert today) the AQI **drops to Satisfactory or better (<= 100)**: first such run in the next 12 h ("good time for a walk until 11 AM") | Low |
| `heat` | weather | heat metric (max of heat index and temperature) **>= 39 °C** in the next 12 h (risk_config: IMD heat-wave criterion) | worst member level in those hours |
| `cold` | weather | temperature **<= 4 °C** in the next 12 h (risk_config: IMD cold-wave criterion) | worst member level in those hours |
| `level_rise` | family | a member's level in the next 3 h is **>= 2 steps above their 08:00 local level** (from 08:00 on) | the new level |
| `routine` | routine | a routine **starts within 2 h** at **High+**; body gives the best lower-risk window today from `find_safe_hours` (or suggests an indoor alternative) | the level at the routine's start |

- **Dedupe**: `hourly:<rule>:<member_id | all>:<local date>:<day part>`, day parts
  night 0-5, morning 5-12, afternoon 12-17, evening 17-22, night 22-24 (local time).
- **Cap**: 6 hourly alerts per user per local day (counted by the `hourly:` keys).
- **Quiet hours** (`quiet_start`-`quiet_end`, `User.timezone`): alerts are stored, not pushed.
- Text: short deterministic templates (`rules.py`). Member names appear only in the stored
  alert (the user's own data), never in an LLM prompt.

Example (real dry run, 2026-12-09, Jalandhar):

```
[air | Low] Air is better: good time for a walk until 6:30 PM
  Forecast AQI is 97 or lower (Satisfactory or better) from 1:30 PM to 6:30 PM.
  A good window for a walk or to air your home.
```

## 3. Optional AI sentence (Very High / Dangerous only)

- Research agent (fast model, `research` role): local knowledge search (2 approved
  passages) -> ONE sentence + `source_id`; then the deterministic safety filter; then the
  Safety reviewer (`verifier` role, temperature 0) must say safe **and** grounded.
- Appended as `"<sentence> (Source: <publisher>)"`; the alert gets `ai_written = true`.
- At most **20 per UTC day for all users** (`ALERTS_AI_DAILY_LIMIT`, counted from stored
  alerts); a failed attempt does not use the budget. Any failure -> template text only.
- The LLM sees only the event kind (air/heat/cold), the level and the passages.

## 4. `GET /dashboard/outlook` (Bearer)

409 without a home location, 503 without environmental data.

```json
{
  "disclaimer": "...",
  "timezone": "Asia/Kolkata",
  "generated_at": "2026-12-09T08:24:30Z",
  "members": [{"member_id": "uuid", "name": "Priya", "date": "2026-12-09",
               "best": [{"start": "2026-12-09T15:30+05:30", "end": "2026-12-09T17:30+05:30",
                         "reason": "Lowest forecast risk in the daytime (Low, score 4); main factor: air quality"}],
               "avoid": [{"start": "...", "end": "...", "reason": "Very High risk, mainly air quality"}]}],
  "grap": {"stage": 1, "label": "Stage I: Poor air quality (AQI 201-300)",
           "note": "Derived from AQI; check CAQM for the official order.", "aqi_24h": 250} | null,
  "ventilation": {"advice": "...", "open_windows": [{"start": "...", "end": "..."}]} | null,
  "season": {"key": "winter_smog", "title": "Winter smog season", "tips": ["..."], "source_ids": ["mohfw_air"]},
  "data": [{"metric": "aqi", "value": 65, "unit": "CPCB AQI (Satisfactory)", "source": "Open-Meteo Air Quality",
            "station_or_model": "CAMS model, AQI computed from PM", "distance_km": null, "as_of": "2026-12-09T08:00:00Z"},
           {"metric": "pm2_5", "value": 86.3, "unit": "µg/m³", "source": "OpenAQ (CPCB)",
            "station_or_model": "Civil Line, Jalandhar - PPCB", "distance_km": 12.7, "as_of": "2026-12-09T07:15:00Z"}]
}
```

- **members**: remaining daytime (06:00-21:00 local) of today, or tomorrow from 20:00.
  `best` = up to 2 two-hour windows from `find_safe_hours`, **only below High** (empty when
  every window is High+); `avoid` = up to 3 runs of High+ hours. Times are local ISO.
- **grap**: only for homes inside the Delhi-NCR box (27.6-29.6 N, 76.0-78.3 E). Stage from the
  24-hour mean CPCB AQI (>= 16 hourly values): Stage I > 200 (Poor), II > 300 (Very Poor),
  III > 400 (Severe), IV > 450 (Severe+); stage 0 = no stage. Bands per CAQM's GRAP schedule
  (stages named by AQI category; the Stage I 201-300 band was confirmed in a 2025 CAQM order;
  CAQM revised the actions in Nov 2025 and Sep 2026). Always "check CAQM for the official order".
- **ventilation**: current AQI Poor+ -> "keep windows closed", no windows. Otherwise up to 2
  cleanest runs of hours with AQI <= 100 in the next 12 h, between 06:00 and 22:00 local;
  none -> short-airing advice.
- **season** (India, by month): Oct-Jan `winter_smog`, Feb-Mar `pleasant`, Apr-Jun
  `summer_heat`, Jul-Sep `monsoon` (mosquitoes). Tips are fixed text from the named sources.
- **data**: model AQI/PM (Open-Meteo/CAMS), the nearest fresh OpenAQ station (name,
  distance), and current weather (temperature, feels like, humidity, UV), each with `as_of`.

## 5. Web push

Table `push_subscriptions` (id, user_id -> users CASCADE, endpoint unique https, p256dh,
auth, created_at), RLS enabled, no policies.

| Endpoint | Body | Response |
|---|---|---|
| `GET /push/public-key` (Bearer) | | `{"key": "<VAPID public key, base64url>"}`; 503 if not configured |
| `POST /push/subscribe` (Bearer) | `{"endpoint": "https://...", "keys": {"p256dh": "...", "auth": "..."}}` (the browser's `subscription.toJSON()`; `expirationTime` accepted and ignored) | 201 `{"subscribed": true}`; the same endpoint again moves to the current user |
| `DELETE /push/subscribe` (Bearer) | `{"endpoint": "https://..."}` | 204 (idempotent) |

- pywebpush with VAPID (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`;
  `scripts/generate_vapid_keys.py` writes them and `ALERTS_CRON_SECRET` into `backend/.env`).
- Sent only when the user's `browser_push` setting is **on** and it is not quiet hours.
  Payload: `{"title", "body", "url"}` (url = the alert's `action_url`), TTL 3 h.
- A 404/410 from the push service removes that subscription.

## 6. Alerts API changes

- `type` may now be `routine`; `AlertRead` has `action_url` (string or null).
- New column `alerts.ai_written` (internal, not in the API).

## 7. Tools

- `scripts/run_alerts_once.py --email you@example.com`: the job for one account; **dry run by
  default** (rolled back, no push, no AI), `--save` stores and pushes like the real job.
- `scripts/generate_vapid_keys.py [--force]`.

## 8. Differences from the original request

- `GET /dashboard/outlook` adds `disclaimer`, `timezone`, `generated_at`, `members[].date`,
  `grap.aqi_24h` and `season.source_ids`; times are local ISO strings.
- `grap` is `null` outside Delhi-NCR **and** when there are fewer than 16 hourly AQ values;
  inside NCR with AQI <= 200 it is `{"stage": 0, ...}`.
- `best` windows are omitted when they would be High or worse.
- The AI sentence uses the `research` and `verifier` roles (both on the fast 20b model).
- `run_alerts_once.py` is a dry run unless `--save`.
- GRAP Stage III/IV bands (401-450, > 450) could not be re-checked against the Sep 2026
  CAQM revision text; they are the published category bands.
