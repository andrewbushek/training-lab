"""Request-local dates; never persist device timezone or rewrite recorded history."""
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def request_clock(device_zone, profile_zone, now=None):
    now = now or datetime.now(timezone.utc)
    for name, source in [(device_zone, 'device'), (profile_zone, 'profile'), ('UTC', 'fallback')]:
        if not isinstance(name, str) or not name or len(name) > 80:
            continue
        try:
            zone = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            continue
        local = now.astimezone(zone)
        return {'timezone': name, 'source': source, 'localDate': local.date().isoformat(),
                'localTime': local.isoformat(timespec='minutes'), 'weekday': local.strftime('%A'),
                'tomorrow': (local.date() + timedelta(days=1)).isoformat(),
                'tomorrowWeekday': (local.date() + timedelta(days=1)).strftime('%A')}
