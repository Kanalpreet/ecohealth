"""Domain limits shared by database CHECK constraints and Pydantic schemas.

Keeping them in one place means the database and the API can never disagree.
"""

from typing import Literal, get_args

# ---- Text lengths ----
NAME_MAX_LENGTH = 100
EMAIL_MAX_LENGTH = 254  # RFC 5321 practical maximum
ACTIVITY_MAX_LENGTH = 100
CONDITION_CODE_MAX_LENGTH = 50
PASSWORD_MIN_LENGTH = 10  # NIST SP 800-63B-style policy, see docs/auth.md
PASSWORD_MAX_LENGTH = 128

# ---- Coordinates ----
LAT_MIN, LAT_MAX = -90.0, 90.0
LON_MIN, LON_MAX = -180.0, 180.0
# Home coordinates are rounded to 2 decimals (~1.1 km). Environmental data is
# grid-based at km scale, and coarser storage limits exposure of exact homes.
HOME_COORDINATE_DECIMALS = 2
HOME_LAT_PRECISION = 5  # Numeric(5,2): -90.00 .. 90.00
HOME_LON_PRECISION = 6  # Numeric(6,2): -180.00 .. 180.00

# ---- Family members ----
AGE_MIN, AGE_MAX = 0, 120
SENSITIVITY_MIN, SENSITIVITY_MAX = 0.5, 2.0
SENSITIVITY_DEFAULT = 1.0
MAX_CONDITIONS = 10
# Format only (e.g. "asthma", "heart_disease"). The approved list of
# conditions is a product decision for the risk-engine milestone.
CONDITION_CODE_PATTERN = r"^[a-z][a-z0-9_]*$"
# Phase 1: who the member is to the account holder. "self" = the account holder
# (exactly one per user, created at registration; see docs/api-contract-phase1.md).
Relation = Literal[
    "self", "father", "mother", "spouse", "son", "daughter", "brother", "sister",
    "grandfather", "grandmother", "other",
]
RELATIONS: tuple[str, ...] = get_args(Relation)
RELATION_MAX_LENGTH = 16
HEALTH_NOTES_MAX_LENGTH = 300
MAX_CONDITION_SUGGESTIONS = 5

# ---- Emergency card (Phase 1) ----
MAX_EMERGENCY_CONTACTS = 3
PHONE_MAX_LENGTH = 20
PHONE_PATTERN = r"^\+?[0-9][0-9 ()-]{5,18}[0-9]$"

# ---- Time zones ----
# IANA name (e.g. "Asia/Kolkata"). Routine start times are local clock times
# interpreted in the user's time zone.
DEFAULT_TIMEZONE = "Asia/Kolkata"
TIMEZONE_MAX_LENGTH = 64

# ---- Routines ----
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[str, ...] = get_args(Weekday)

# ---- Trips (Travel Mode, docs/travel.md) ----
TripType = Literal["work", "holiday", "trek", "pilgrimage", "beach"]
TRIP_TYPES: tuple[str, ...] = get_args(TripType)
TRIP_TYPE_MAX_LENGTH = 16
PLACE_MAX_LENGTH = 120
MAX_TRIPS_PER_USER = 20
MAX_STOPS_PER_TRIP = 10
MAX_TRIP_DAYS = 60  # inclusive: start_date..end_date
MAX_TRAVELLERS_PER_TRIP = 10  # = max family members per user

# ---- Alerts (docs/alerts.md) ----
AlertType = Literal["air", "weather", "family", "travel", "routine"]
ALERT_TYPES: tuple[str, ...] = get_args(AlertType)
ALERT_TYPE_MAX_LENGTH = 16
# Same names as the risk engine levels (risk_config.LEVEL_ORDER; a unit test checks they match).
AlertLevel = Literal["Low", "Moderate", "High", "Very High", "Dangerous"]
ALERT_LEVELS: tuple[str, ...] = get_args(AlertLevel)
ALERT_LEVEL_MAX_LENGTH = 16
ALERT_TITLE_MAX_LENGTH = 120
ALERT_BODY_MAX_LENGTH = 1000
ALERT_DEDUPE_KEY_MAX_LENGTH = 200
ALERT_ACTION_URL_MAX_LENGTH = 200  # a same-site path such as "/dashboard"
ALERT_MAX_MEMBER_IDS = MAX_TRAVELLERS_PER_TRIP  # = max family members per user
ALERTS_PAGE_SIZE = 20
ALERT_RETENTION_DAYS = 90
