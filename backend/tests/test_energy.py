from types import SimpleNamespace
from app.services.energy import energy_view,intake_fingerprint
from app.garmin.map import map_wellness

def snap():
    return SimpleNamespace(as_of='2026-11-08',notes=[{'id':'m','kind':'meal','date':'2026-11-07','data':{'calories':2000,'occurredAt':'2026-11-07T13:00:00-03:00'}}],wellness=[{'date':'2026-11-07','totalDailyCalories':2500}],activities=[{'date':'2026-11-07','calories':800}])

def test_partial_intake_never_claims_deficit_and_workout_not_double_counted():
    s=snap();d=energy_view(s)['weeks'][0]['days'][-2]
    assert d['balance'] is None
    s.notes.append({'id':'review','kind':'weekly-review','createdAt':'2026-11-08T12:00:00Z','data':{'intakeCompleteDate':'2026-11-07','intakeComplete':True,'intakeFingerprint':intake_fingerprint(s,'2026-11-07')}})
    w=energy_view(s)['weeks'][0];d=w['days'][-2]
    assert d['balance']==-500 and d['workoutCalories']==800
    assert w['balance'] is None and w['partialBalance']==-500 and w['completeDays']==1
    s.notes[0]['data']['calories']=2100
    assert energy_view(s)['weeks'][0]['days'][-2]['balance'] is None

def test_unknown_burn_and_today_never_produce_balance():
    s=snap();s.wellness=[]
    assert energy_view(s)['weeks'][0]['days'][-2]['burn'] is None
    assert energy_view(s)['weeks'][0]['days'][-1]['status']=='today-in-progress'

def test_verified_garmin_nested_calories_map_without_adding_activity_energy():
    r=map_wellness({'calendarDate':'2026-11-07','calories':{'burnedTotal':2500,'burnedActive':800,'burnedResting':1700}},None)
    assert r['totalDailyCalories']==2500 and r['activeDailyCalories']==800
    assert map_wellness({'calendarDate':'2026-11-07'},None)['totalDailyCalories'] is None
