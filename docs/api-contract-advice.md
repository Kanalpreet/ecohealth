# Advice API contract (DRAFT)

> **DRAFT.** The shapes below are agreed so the frontend can build the advice UI in
> Preview now, with mock data. The endpoints are **implemented in A3**. Field names and
> types are fixed. New optional fields may still be added.

Backend models: `backend/app/ai/schemas.py` (`FamilyAdvice`, `TripAdvice`,
`MemberAdviceCard`, `SourceRef`). Background: [ai.md](ai.md).

## Common rules

- **Auth:** every endpoint needs `Authorization: Bearer <access token>`. Another user's
  advice or trip returns **404**, like all other resources ([auth.md](auth.md)).
- **Times** are ISO 8601 in **UTC** with a `Z` suffix, for example `"2026-11-29T06:00:00Z"`.
- **Levels, scores and top factors come only from the deterministic risk engine.**
  `source: "ai"` means only the *text* (summary, actions, why) was written by an LLM
  and checked by the safety layers.
- **`disclaimer`** is always present. Show it on every advice view.
- **AI problems are never errors.** When AI is off, over its limit or failing, the
  response is still `200` with `source: "template"` and a note in `notes`.
- **`relation`** is a pseudonym label ("Father", "Member 2"). Show the member's real
  name by looking up `member_id` in `GET /members`. The backend never sends names to an LLM.

### Advice object

| Field | Type | Notes |
|---|---|---|
| `id` | uuid \| null | Id of the stored advice (needed for feedback). `null` while `generating` |
| `status` | `"ready"` \| `"generating"` \| `"unavailable"` | See below |
| `source` | `"ai"` \| `"template"` | Who wrote the text |
| `summary` | string | 1-3 sentences for the whole family / trip |
| `members` | MemberAdviceCard[] | One per member (trip: per traveller); `[]` when `unavailable` |
| `generated_at` | datetime (UTC) | |
| `valid_until` | datetime (UTC) | Refresh after this (currently generated_at + 3 h) |
| `disclaimer` | string | Always show |
| `prompt_version` | string \| null | `null` for template advice |
| `engine_version` | string | Risk engine version |
| `template_version` | string | Template text version |
| `notes` | string[] | For example "Showing standard advice ..." or missing-data notes |
| `trip_id`, `plan_version` | uuid, string | **Trip advice only** |

`status`:
- `ready`: show the advice.
- `generating`: AI advice is being written. `members` may hold the template advice to
  show meanwhile. Poll again after `retry_after_seconds` (top-level field, default 5).
- `unavailable`: no levels exist, for example environmental data is down. Show `summary`
  and `notes`.

### MemberAdviceCard

| Field | Type | Notes |
|---|---|---|
| `member_id` | uuid | Real id, for the name lookup |
| `relation` | string | Pseudonym label |
| `level` | `"Low"` \| `"Moderate"` \| `"High"` \| `"Very High"` \| `"Dangerous"` \| null | From the engine |
| `score` | int 0-100 \| null | From the engine |
| `top_factors` | (`"air_quality"` \| `"heat"` \| `"cold"` \| `"temperature_swing"` \| `"uv"` \| `"altitude"`)[] | From the engine |
| `actions` | string[] (2-5) | Short imperative sentences |
| `why` | string | Explanation in plain language |
| `sources` | `{title, publisher, url}`[] | `url` may be `null` (not yet verified) |

## GET /advice/today

Daily family advice for the signed-in user (Home Mode).

- `200`: an advice object (`status` may be `ready` or `generating`).
- `409`: home location not set (same message as `/family/risk`).
- `404`: the user has no family members yet. The detail says to add one.

```json
{
  "id": "6f1c2b9e-1d3a-4c55-9a0e-6a7f2b1c9d10",
  "status": "ready",
  "source": "ai",
  "summary": "Air quality is very poor in New Delhi today. Keep outdoor activity short, especially for Priya and Papa.",
  "members": [
    {
      "member_id": "0b8e3a52-5f0e-4f6a-9d1c-2a4b6c8d0e12",
      "relation": "Member 1",
      "level": "Very High",
      "score": 70,
      "top_factors": ["air_quality", "cold"],
      "actions": [
        "Move your morning run indoors today.",
        "Keep your inhaler with you and use it as prescribed.",
        "Keep windows closed while outdoor air is most polluted."
      ],
      "why": "The AQI is 346 (Very poor) and asthma increases sensitivity to polluted air. Your 06:30 run falls in the most polluted hours.",
      "sources": [
        {"title": "National Air Quality Index (2014)", "publisher": "Central Pollution Control Board (CPCB), MoEFCC", "url": null},
        {"title": "Global Strategy for Asthma Management and Prevention (2024)", "publisher": "Global Initiative for Asthma (GINA)", "url": null}
      ]
    }
  ],
  "generated_at": "2026-11-29T06:00:00Z",
  "valid_until": "2026-11-29T09:00:00Z",
  "disclaimer": "EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis. ...",
  "prompt_version": "a3-1.0.0",
  "engine_version": "1.1.1",
  "template_version": "1.0.0",
  "notes": []
}
```

The `summary` example uses names: in A3 the backend maps labels back to the user's own
member names in the text it returns. The LLM itself only ever saw "Member 1".

Template advice (AI off, over its limit or failing) has the same shape:

```json
{
  "id": "a3d9...",
  "status": "ready",
  "source": "template",
  "summary": "Highest level in the family today: Very High, mainly from air quality. 3 of 3 members are at High or above.",
  "members": [ { "...": "same card shape" } ],
  "generated_at": "2026-11-29T06:00:00Z",
  "valid_until": "2026-11-29T09:00:00Z",
  "disclaimer": "EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis. ...",
  "prompt_version": null,
  "engine_version": "1.1.1",
  "template_version": "1.0.0",
  "notes": ["Showing standard advice based on the risk engine (AI-written advice is not available right now)."]
}
```

Generating (template shown meanwhile):

```json
{"id": null, "status": "generating", "source": "template", "retry_after_seconds": 5, "summary": "...", "members": ["..."], "...": "..."}
```

## POST /advice/today/refresh

Generates new daily advice now, ignoring the stored advice. Empty body.

- `202`: `{"status": "generating", "retry_after_seconds": 5}`. Then poll `GET /advice/today`.
- `200`: the new advice object, when generation finished within the request.
- `429`: refresh rate limit, with a `Retry-After` header in seconds:

```json
{"detail": "Advice was refreshed recently. Try again in 10 minutes.", "retry_after_seconds": 600}
```

Planned limit: 1 refresh per 10 minutes per user. It also counts toward the daily AI run
limit. When the **daily AI limit** is reached, refresh still returns `200` with
template advice and the note "Daily AI advice limit reached; showing standard advice."
It is not a 429.

## GET /trips/{id}/advice

Advice for one trip, built on the Trip Health Plan (`GET /trips/{id}/plan`, see
[api-contract-trips-alerts.md](api-contract-trips-alerts.md)). There is one card per traveller.
`level` and `score` are the traveller's worst level over the trip, from the plan.

- `200`: advice object plus `trip_id` and `plan_version`.
- `404`: trip not found or not yours.

```json
{
  "id": "c0a4...",
  "trip_id": "5e2f7c1a-8b9d-4e3f-a1b2-c3d4e5f60718",
  "status": "ready",
  "source": "template",
  "summary": "Highest level on this trip: High, mainly from altitude. Altitude risk for the trip: high.",
  "members": [
    {
      "member_id": "00000000-0000-0000-0000-000000000001",
      "relation": "Member 1",
      "level": "High",
      "score": 58,
      "top_factors": ["altitude", "cold"],
      "actions": [
        "Go up slowly and rest on arrival before going higher.",
        "Limit time outdoors in the early morning and late at night, when it is coldest.",
        "If anyone feels unwell at altitude, do not go higher and get medical advice promptly.",
        "Pack: Pulse oximeter.",
        "If anyone feels unwell, contact a qualified healthcare professional."
      ],
      "why": "Highest level on this trip: High (score 58) at Pangong Tso, mainly from altitude and cold. Heart disease increases sensitivity to heat, cold and air quality.",
      "sources": [
        {"title": "Clinical Practice Guidelines for Prevention and Treatment of Acute Altitude Illness (2019 update)", "publisher": "Wilderness Medical Society", "url": null}
      ]
    }
  ],
  "generated_at": "2026-11-29T06:00:00Z",
  "valid_until": "2026-11-29T09:00:00Z",
  "disclaimer": "EcoHealth is a risk-awareness tool, not medical advice and not a diagnosis. ...",
  "prompt_version": null,
  "engine_version": "1.1.1",
  "plan_version": "1.0.0",
  "template_version": "1.0.0",
  "notes": ["Showing standard advice based on the risk engine (AI-written advice is not available right now)."]
}
```

## POST /advice/{id}/feedback

Body:

```json
{"useful": false, "reason": "Too generic"}
```

- `useful`: bool, required.
- `reason`: string, optional, at most 500 characters. It is stored as written and
  never sent to an LLM.
- `204`: saved. Sending again replaces the earlier feedback.
- `404`: advice not found or not yours.
- `422`: invalid body.

## Errors and limits (summary)

| Situation | Response |
|---|---|
| Not signed in / token expired | `401` |
| Advice or trip of another user | `404` |
| No home location (`/advice/today`) | `409` |
| No family members (`/advice/today`) | `404` with a detail message |
| Refresh too often | `429` + `Retry-After` |
| Daily AI limit reached, AI disabled, all LLM providers down | `200`, `source: "template"`, note in `notes` |
| Environmental data down | `200`, `status: "unavailable"`, `members: []`, notes explain |
| Invalid feedback body | `422` |

Error bodies use the API's usual shape: `{"detail": "..."}`.
