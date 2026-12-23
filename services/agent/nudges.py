"""Nudges (section 8.8): at most 3 a day on the laptop, 90 minutes apart, quiet at night.

After three dismissals in a row the limit is halved. Each nudge is one sentence with one
action, which the tool's argument check already enforces.
"""
from datetime import datetime, timedelta, timezone

LIMITS = {"laptop": 3, "phone": 3, "watch": 2}
QUIET = (22, 7)                                  # none between 22:00 and 07:00
MIN_GAP_MINUTES = 90


def _now():
    return datetime.now(timezone.utc)


def allowed(store, device="laptop"):
    """Can this device take a nudge right now, and if not, why not?"""
    now = _now()
    if QUIET[0] <= now.hour or now.hour < QUIET[1]:
        return {"ok": False, "why": "quiet hours: 22:00 to 07:00 (section 8.8)"}
    today = now.strftime("%Y-%m-%d")
    rows = store.nudges(device=device, since=(now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    day_rows = [r for r in rows if r["created_at"][:10] == today]
    dismissed = 0
    for r in sorted(rows, key=lambda r: r["created_at"]):
        if r["state"] == "dismissed":
            dismissed += 1
        else:
            dismissed = 0
    limit = LIMITS.get(device, 3)
    if dismissed >= 3:
        limit = max(1, limit // 2)               # three dismissals in a row halve the limit
    if len([r for r in day_rows if r["state"] != "suppressed"]) >= limit:
        return {"ok": False, "why": f"the daily limit of {limit} is used up"}
    if rows:
        last = max(datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) for r in rows)
        if (now - last) < timedelta(minutes=MIN_GAP_MINUTES):
            return {"ok": False, "why": f"nudges are at least {MIN_GAP_MINUTES} minutes apart"}
    return {"ok": True, "why": ""}
