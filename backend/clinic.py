"""The clinic's clock and opening hours. Every visit starts on a fixed 30 minute grid."""

from datetime import datetime, timedelta, timezone

INDIA = timezone(timedelta(hours=5, minutes=30))

OPENS = 9
CLOSES = 17
SUNDAY = 6
VISIT = timedelta(minutes=30)
DAYS_AHEAD = 60

HOURS_TEXT = "Monday to Saturday, 9 AM to 5 PM, one visit every 30 minutes"


def now():
    """Clinic time. The server runs on UTC, which is a day behind until 5:30 AM in India."""
    return datetime.now(INDIA).replace(tzinfo=None)


def to_clinic_time(value):
    if value.tzinfo is None:
        return value

    return value.astimezone(INDIA).replace(tzinfo=None)


def day_slots(day):
    """Every start time on one date, or none if the clinic is closed."""
    if day.weekday() == SUNDAY:
        return []

    first = datetime(day.year, day.month, day.day, OPENS)
    count = int(timedelta(hours=CLOSES - OPENS) / VISIT)

    return [first + VISIT * step for step in range(count)]


def calendar(days=14):
    """The coming dates written out, because models get weekday arithmetic wrong."""
    today = now()
    coming = ", ".join(f"{today + timedelta(days=step):%A %Y-%m-%d}" for step in range(days))

    return (
        f"It is now {today:%A %Y-%m-%d}, {today:%H:%M}. The coming days are: {coming}. "
        "Look dates up in that list and never work them out yourself."
    )
