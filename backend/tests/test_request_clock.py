from datetime import datetime, timezone
from app.services.request_clock import request_clock
import pytest

@pytest.mark.parametrize('zone,instant,day,tomorrow', [
 ('America/Sao_Paulo','2026-11-09T00:30:00+00:00','2026-11-08','Monday'),
 ('Pacific/Kiritimati','2026-11-08T12:30:00+00:00','2026-11-09','Tuesday'),
 ('America/New_York','2026-03-08T06:30:00+00:00','2026-03-08','Monday'),
 ('America/New_York','2026-03-08T07:30:00+00:00','2026-03-08','Monday'),
 ('America/New_York','2026-11-01T05:30:00+00:00','2026-11-01','Monday'),
 ('America/New_York','2026-11-01T06:30:00+00:00','2026-11-01','Monday'),
])
def test_device_date_boundary_and_dst(zone, instant, day, tomorrow):
    result=request_clock(zone,'UTC',datetime.fromisoformat(instant))
    assert result['localDate']==day
    assert result['tomorrowWeekday']==tomorrow
    assert result['source']=='device'

def test_invalid_zone_fallback_and_travel():
    now=datetime(2026,11,9,0,30,tzinfo=timezone.utc)
    assert request_clock('invalid','America/Los_Angeles',now)['source']=='profile'
    assert request_clock(None,'invalid',now)['source']=='fallback'
    assert request_clock('Asia/Tokyo','America/Los_Angeles',now)['localDate']=='2026-11-09'
    assert request_clock('America/Los_Angeles','Asia/Tokyo',now)['localDate']=='2026-11-08'
