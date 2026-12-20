# Alerts (backend go T3)

Code: `app/models/alert.py`, `app/schemas/alert.py`, `app/services/alerts.py`,
`app/api/alerts.py`, `app/api/me.py` (settings), `app/services/travel/alerts.py`
(travel alert rule). Contract: [api-contract-trips-alerts.md](api-contract-trips-alerts.md).
Tables: [database.md](database.md#alerts-see-alertsmd).

## What an alert is (plain language)

An **alert** is a short, stored message for one user: *"something about the air, the
weather, your family's routines or a trip needs your attention"*. It has a **type**, a
**level**, a title and a body, may name family members and a trip, and the user can say
whether it was **useful**. Alerts are created only by the backend, never by clients.

| Field | Meaning |
|---|---|
| `type` | `air` (air quality), `weather` (heat, cold, temperature swings), `family` (daily brief, level rises), `travel` (trips), `routine` (a routine at risk, Phase 4) |
| `action_url` | Phase 4: where the app opens the alert (same-site path, e.g. `/dashboard`), or `null` |
| `level` | the risk engine's level names: `Low`, `Moderate`, `High`, `Very High`, `Dangerous` |
| `title`, `body` | 1–120 and 1–1,000 characters; plain text, no medicine names or diagnoses |
| `member_ids` | the family members it is about (own members only; empty = everyone) |
| `trip_id` | the trip (travel alerts); set to `null` if the trip is deleted |
| `dedupe_key` | internal: the same key is never stored twice for a user (not exported) |
| `useful`, `feedback_at` | the user's latest feedback (`null` = none yet) |

## Feed

`GET /alerts?type=&cursor=`: newest first, **20 per page**, optional type filter.

**Keyset (cursor) pagination**: instead of "page 3" (which skips or repeats items when new
alerts arrive), the client gets `next_cursor`, an opaque token that encodes the position
of the last item (`created_at`, `id`). The next page is "everything older than that
position": `created_at < t OR (created_at = t AND id > last_id)`, ordered by
`created_at DESC, id ASC`, which the index `(user_id, created_at DESC, id)` serves
directly. The cursor is base64url JSON (not secret: it only holds a time and an id, and
every query is still scoped to the current user); anything malformed gives 422.
`next_cursor` is `null` on the last page.

## Feedback

`POST /alerts/{id}/feedback {"useful": true|false}` sets `useful` and `feedback_at`;
calling it again changes the answer (latest wins). Another user's alert gives **404**.

## Settings

`GET /me/alert-settings` returns the user's settings, or the **defaults** when the user
never changed them (no row is stored until the first `PATCH`):

| Setting | Default | Meaning |
|---|---|---|
| `daily_brief_email` | `true` | a daily email summary (sending comes with the scheduler) |
| `browser_push` | `false` | web push notifications (needs browser permission later) |
| `quiet_start`, `quiet_end` | `"22:00"`, `"06:00"` | no push notifications in this local window (`User.timezone`; may cross midnight) |

`PATCH` accepts any subset; times are `"HH:MM"`; `quiet_start` must differ from
`quiet_end`.

## Creating alerts: one service function

```python
alerts.create_alert(db, user_id, alert_type="air", level="High", title=..., body=...,
                    member_ids=[...], trip_id=None, dedupe_key="air:2026-11-30")
```

- The **only** way alerts are created (trip flow now, the scheduler later).
- Validates type, level, lengths, and that `member_ids` / `trip_id` belong to the user.
- **Deduplication**: `INSERT … ON CONFLICT (user_id, dedupe_key) DO NOTHING`; returns
  `None` when the alert already exists, so retries and concurrent workers never create
  duplicates. `dedupe_key=None` means "no deduplication".
- Never commits: the caller owns the transaction.

### Travel alert (now)

When a trip is **created**, or its **stops or travellers change** (`PATCH` with `stops` or
`member_ids`), the API builds the Trip Health Plan (without hospitals, 10 s budget). If any
traveller's overall level is **High or above**, it creates ONE `travel` alert:

- title: `"<trip name>: <worst level> risk for <names>"`, e.g. *"Leh trip: Very High risk
  for Papa"*; body: *"See the Trip Health Plan for altitude advice, warnings and the
  packing list."*; `member_ids` = the travellers at High or above; `trip_id` = the trip.
- `dedupe_key = "travel:<trip_id>:<hash of the plan inputs>"`: dates, stop coordinates,
  elevations and dates, and each traveller's id, age, conditions and sensitivity. Renaming
  the trip or re-sending the same stops creates nothing new; changed inputs that are still
  High create one new alert.
- **Never fails the trip request**: any error is logged (class name only) and the trip
  response is returned as usual.

## Retention

`alerts.cleanup_old_alerts(db)` deletes alerts older than **90 days** (all users). It is
not scheduled yet (backend go 12). `DELETE /me` removes all alerts and settings
(cascade); `GET /me/export` contains them (DPDP).

## The scheduler (Phase 4: built)

The hourly job `POST /internal/run-alerts` (GitHub Actions, minute 7 of every hour) checks
every user with a home location: one snapshot per grid cell, the risk engine per member for
the next 12 hours, deterministic rules (air turns bad / good again, heat, cold, member level
rise, routine at risk), max 6 alerts per user per day, dedupe per rule + member + day part,
web push outside quiet hours, and `cleanup_old_alerts()`. New alert type `routine`, new
fields `action_url` and (internal) `ai_written`. Full contract:
[api-contract-phase4.md](api-contract-phase4.md). The daily brief email is still not sent.

## Dev helper

```powershell
backend\.venv\Scripts\python.exe scripts\seed_alerts.py --email you@example.com
```

Creates six sample alerts (labelled "(sample)") for an existing user through
`create_alert()` with fixed dedupe keys (safe to re-run). Refuses to run when
`APP_ENV=production`. Prints counts only.

## Tests

- Unit (`tests/unit/test_alerts.py`): cursor encode/decode and invalid cursors, settings
  and feedback validation, `create_alert` input checks, dedupe keys (plan inputs), travel
  alert rule, the seed script's production guard.
- Integration (`tests/integration/test_api_alerts.py`, Supabase, rolled back): pagination
  and type filter, feedback set/change, ownership 404s, settings defaults and partial
  updates, `create_alert` dedupe and ownership checks, DB constraints, cleanup, travel
  alert once for a high-risk trip and not for a low-risk trip, alert failure never fails a
  trip, trip deletion keeps alerts, export, `DELETE /me` cascade.
