"""Interval arithmetic: what the title, the minutes and the miles of a workout add up to. Made-up data only."""
from copy import deepcopy
from datetime import date
import pytest
from app.domain import workout
from app.domain.plan import build_plan
from app.services.views import _apply_season_workout, _attach_weather

SOURCE = '3 × 10 min at 6:19/mi, 2 min jog recoveries with 2 mi warm-up and cool-down'

def fixture():
    return build_plan(as_of=date(2026, 12, 22), activities=[{'id': 'sample-monday', 'date': '2026-12-21', 'sport': 'running', 'name': 'Easy run', 'distanceMeters': 4 * workout.MILE}], load_today=None,
        recovery={}, anchors={'easy': 540/1.609344, 'threshold': 379/1.609344,
        'easyLabel': '9:00 /mi', 'thresholdLabel': '6:12 to 6:31 /mi',
        'thresholdSource': 'sample', 'goalLabel': '6:45 /mi'},
        goal_seconds=10800, pr_comparison={}, mileage_miles=40, long_run_miles=16,
        run_day_miles={'Saturday': 16},
        available_days=['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'])

def run(plan):
    return next(s for d in plan['days'] for s in d['sessions'] if s.get('fromSeason'))

def assert_sum(s):
    assert sum(x['count']*x['distanceMeters'] for x in s['workoutSegments']) == pytest.approx(s['distanceMeters'])

def hot(plan):
    plan['forecast'] = {'status': 'available', 'days': [
        {'date': d['date'], 'suggestedWindows': [{
            'startLocal': d['date']+'T06:00-08:00', 'endLocal': d['date']+'T07:00-08:00',
            'temperatureC': 24, 'feelsLikeC': 26, 'dewPointC': 20, 'precipProbabilityPct': 0}], 'heat': {
            'startSlowdownPct': 6.7, 'level': 'hot', 'highC': 35, 'highFeelsLikeC': 39,
            'hottestHour': '15:00', 'basis': 'Synthetic forecast', 'peakSlowdownPct': 10}}
        for d in plan['days']]}
    _attach_weather(plan)

def test_dec22_preserves_timed_workout_and_rebalances_easy_miles_only():
    plan = fixture(); season = {'workout': SOURCE, 'miles': 40, 'longRunMiles': 16}
    saved = deepcopy(season); before = deepcopy(plan)
    _apply_season_workout(plan, season); s = run(plan)
    assert season == saved
    assert s['allocationDistanceMeters']/workout.MILE == pytest.approx(4, abs=.001)
    assert s['distanceMeters']/workout.MILE == pytest.approx(4 + 1800/379 + 240/540)
    assert plan['targetMiles'] == plan['plannedRunMiles'] == 40
    assert plan['workoutConflict'] is None
    assert max(s['distanceMeters'] for d in plan['days'] for s in d['sessions'])/workout.MILE == pytest.approx(16, abs=.01)
    assert plan['days'][0] == before['days'][0]
    assert_sum(s)
    assert [x['count'] for x in s['workoutSegments']] == [1, 3, 2, 1]
    assert s['workoutSegments'][1]['durationSeconds'] == 600
    assert s['workoutSegments'][2]['durationSeconds'] == 120
    assert '3 × 10 min at 6:19 /mi' in s['workoutSteps'][1]
    assert 'Review that assumption' in s['workoutNote']
    assert 'scaled' not in s['workoutNote']
    assert sum(x['distanceMeters'] for d in plan['days'] for x in d['sessions'] if x['sport']=='running')/workout.MILE == pytest.approx(40)
    donors=[x for d in plan['days'] for x in d['sessions'] if x.get('workoutRebalanceNote')]
    assert donors and all(x['distanceMeters'] >= workout.MILE for x in donors)
    assert all(x['distanceMeters'] >= 3 * workout.MILE for x in donors if 'strides' in x['title'].lower())


def test_heat_is_derived_idempotently_for_header_and_steps_and_can_be_removed():
    plan = fixture(); _apply_season_workout(plan, {'workout': SOURCE})
    s = run(plan); baseline = deepcopy(s); hot(plan)
    assert s['paceLabel'] == '6:19 /mi' and s['heatPaceLabel'] == '6:44 /mi'
    assert '6:44 /mi' in s['heatWorkoutSteps'][1] and '6:19' not in ' '.join(s['heatWorkoutSteps'])
    assert s['workoutSteps'] == baseline['workoutSteps']
    assert s['distanceMeters'] < baseline['distanceMeters']
    assert s['workoutSegments'][1]['durationSeconds'] == 600
    assert s['workoutSegments'][1]['paceSecondsPerMile'] == 379
    assert_sum(s)
    assert plan['plannedRunMiles'] == 40
    first = deepcopy(s); _attach_weather(plan); assert s == first
    plan['forecast'] = {'status': 'unavailable'}; _attach_weather(plan)
    assert s == baseline; assert_sum(s)

@pytest.mark.parametrize('text', [
    '5 x 1 mile at 6:30/mi',
    '3 x 10 minutes at 6:19/mi, 120 sec jog, 1 mi warm-up and 2 mi cool-down',
    '4 x 1 km at 7:00/mi, 90 sec easy',
    '20 min at 6:30/mi, 1 mi warm-up and 1 mi cool-down',
    '17 mi long run with the last 4 at 6:52/mi', '16 mi with the last 6 at 6:29/mi'])
def test_legacy_workouts_have_complete_arithmetic_at_multiple_caps(text):
    spec = workout.parse(text); assert spec
    for cap in [.5, 1, 4, 8, 17]:
        s = {'distanceMeters': cap * workout.MILE}; workout.apply(s, spec, 540)
        assert_sum(s); assert all(x['distanceMeters'] >= 0 for x in s['workoutSegments'])
        if cap < 1: assert s['workoutSegments'][0]['kind'] == 'easy'

@pytest.mark.parametrize('text', ['3 x 10 min at 6:19/mi plus 4 miles fast',
    '3 x 10 min at 6:19/mi, then 6 strides', '100 x 10 min at 6:19/mi',
    '3 x 10 min at 0:00/mi', 'Hard fartlek', '17 mi long run with the last 4 at 6:52/mi, 2 mi warm-up and 2 mi cool-down'])
def test_unmeasurable_text_never_replaces_a_bounded_prescription(text):
    plan = fixture(); before = deepcopy(plan); _apply_season_workout(plan, {'workout': text})
    title = 'Long run' if 'long run' in text else 'Threshold'
    target = next(s for d in plan['days'] for s in d['sessions'] if title in s['title'])
    original = next(s for d in before['days'] for s in d['sessions'] if title in s['title'])
    assert target.get('workoutSegments') == original.get('workoutSegments') and target['workoutSteps'] == original['workoutSteps']
    assert 'could not be fully measured' in target['workoutNote']

def test_done_sessions_and_rides_are_not_rewritten():
    plan = fixture()
    for d in plan['days']:
        for s in d['sessions']:
            if 'Threshold' in s['title']: s['status'] = 'done'
        d['sessions'].append({'sport': 'cycling', 'title': 'Easy bike ride', 'status': 'planned', 'durationMinutes': 45})
    before = deepcopy(plan); _apply_season_workout(plan, {'workout': SOURCE}); assert plan == before


def saved_payload():
    from app.store.memory import load_sample
    base = load_sample()
    race = {'id': 'math-sample', 'name': 'Synthetic Marathon', 'date': '2027-03-14',
            'sport': 'running', 'distanceKm': 42.195, 'goalSeconds': 10257, 'legs': []}
    base.update(asOf='2026-12-22', activities=[{'id': 'sample-monday', 'date': '2026-12-21', 'sport': 'running', 'name': 'Easy run', 'distanceMeters': 4 * workout.MILE}], sleep=[], wellness=[], priorLoads=[])
    base['athlete'] = {**base['athlete'], 'races': [race], 'primaryRaceId': race['id'],
                       'goalMarathonSeconds': 10257, 'timezone': 'America/Los_Angeles'}
    base['planPreferences'] = {'mileageMiles': 40, 'runDayMiles': {'Saturday': 16},
                              'availableDays': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'],
                              'rideDays': {'Thursday': 45}, 'strengthSessions': 0}
    base['season'] = {'schemaVersion': 1, 'raceId': race['id'], 'raceDate': race['date'],
        'raceDistanceKm': race['distanceKm'], 'goalSeconds': race['goalSeconds'],
        'summary': 'Synthetic 40-mile week.', 'goalRead': 'Sample only.', 'limitNotes': [],
        'weeks': [{'weekStart': '2026-12-21', 'phase': 'build', 'miles': 40, 'longRunMiles': 16,
                   'workout': SOURCE, 'focus': 'Sample quality session.', 'downWeek': False}]}
    return base


def synthetic_forecast(*args):
    p = fixture(); hot(p)
    return p['forecast']


def test_saved_season_is_fixed_through_plan_today_and_weather_without_plan_storage_writes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.store.memory import JsonStore
    from app.services import views
    monkeypatch.setenv('AUTH_REQUIRED', 'false'); monkeypatch.delenv('K_SERVICE', raising=False)
    monkeypatch.setattr(views, 'forecast', synthetic_forecast)
    path = tmp_path / 'sample.json'
    base = saved_payload(); original = deepcopy(base)
    store = JsonStore(path, sample=True, base_payload=base)
    with TestClient(create_app(store)) as client:
        client.get('/api/session')  # existing local owner binding, outside the read under test
        overlay_before = path.read_bytes()
        plan_response = client.get('/api/plan'); assert plan_response.status_code == 200
        plan = plan_response.json(); s = run(plan); assert_sum(s)
        assert plan['targetMiles'] == plan['plannedRunMiles'] == 40
        assert s['paceLabel'] == '6:19 /mi' and s['heatPaceLabel'] == '6:44 /mi'
        today = client.get('/api/today').json(); weather = client.get('/api/weather').json()
        assert today['session']['workoutSteps'] == s['workoutSteps']
        assert today['session']['distanceMeters'] == s['distanceMeters']
        assert today['session']['workoutSegments'][1]['durationSeconds'] == 600
        assert weather['todayHeatWorkoutSteps'] == s['heatWorkoutSteps']
        assert any(x['sport'] == 'cycling' for d in plan['days'] for x in d['sessions'])
    assert base == original and store.snapshot().season == original['season']
    assert path.read_bytes() == overlay_before  # reads did not migrate or rewrite saved records


@pytest.mark.parametrize("restriction", [
    {"weekFeel": "recovery"}, {"forcedNote": "Every run stays easy."},
    {"preferences": {"runWorkouts": "easy"}},
])
def test_season_fast_finish_cannot_override_easy_running_restrictions(restriction):
    plan = fixture(); plan.update(restriction); before = deepcopy(plan)
    _apply_season_workout(plan, {"workout": "16 mi with the last 6 at 6:29/mi"})
    assert plan == before


@pytest.mark.parametrize('restriction', ['pin-target', 'pin-donors', 'done-donors', 'unsafe-size'])
def test_infeasible_workout_exposes_tradeoff_without_shortening_reps_or_mutating_protected_runs(restriction):
    plan = fixture()
    plan['preferences'] = {'runDayMiles': {'Saturday': 16}}
    source = SOURCE
    if restriction == 'pin-target': plan['preferences']['runDayMiles']['Tuesday'] = 4
    if restriction == 'pin-donors':
        plan['preferences']['runDayMiles'].update({d['weekday']: 4 for d in plan['days'] if d['weekday'] not in ['Tuesday', 'Saturday']})
    if restriction == 'done-donors':
        for day in plan['days']:
            if day['weekday'] not in ['Tuesday', 'Saturday']:
                for s in day['sessions']: s['status'] = 'done'
    if restriction == 'unsafe-size': source = '3 x 60 min at 6:19/mi, 2 min jog, 2 mi warm-up and 2 mi cool-down'
    before = deepcopy(plan)
    _apply_season_workout(plan, {'workout': source})
    session = run(plan)
    assert plan['workoutConflict'] and 'not scheduled' in session['workoutNote']
    assert 'Timed reps have not been shortened' in session['workoutNote']
    assert session['effort'] == 'easy'
    assert [[s['distanceMeters'] for s in d['sessions']] for d in plan['days']] == [[s['distanceMeters'] for s in d['sessions']] for d in before['days']]
    assert_sum(session)
    hot(plan); assert plan['workoutConflict']


def test_distance_reps_keep_their_distance_in_heat_while_timed_recoveries_change_estimate():
    plan = fixture(); _apply_season_workout(plan, {'workout': '3 x 1 mile at 6:19/mi, 2 min jog, 1 mi warm-up and 1 mi cool-down'})
    s = run(plan); before = deepcopy(s); hot(plan)
    assert s['workoutSegments'][1]['distanceMeters'] == before['workoutSegments'][1]['distanceMeters'] == workout.MILE
    assert s['workoutSegments'][2]['durationSeconds'] == 120
    assert s['workoutSegments'][2]['distanceMeters'] < before['workoutSegments'][2]['distanceMeters']
    assert_sum(s)


def test_oversized_fast_section_is_not_squeezed_into_the_long_run():
    plan = fixture(); _apply_season_workout(plan, {'workout': '22 mi long run with the last 18 at 6:29/mi'})
    s = run(plan)
    assert plan['workoutConflict'] and 'protected long-run' in s['workoutNote']
    assert s['distanceMeters']/workout.MILE == pytest.approx(16, abs=.001)
    assert all(x['kind'] == 'easy' for x in s['workoutSegments'])



def test_rebalancing_preserves_planned_rides_and_lifts():
    plan = fixture()
    ride = {'sport': 'cycling', 'title': 'Easy ride', 'status': 'planned', 'durationMinutes': 45}
    lift = {'sport': 'strength', 'title': 'Strength', 'status': 'planned', 'durationMinutes': 30}
    plan['days'][3]['sessions'].extend([deepcopy(ride), deepcopy(lift)])
    _apply_season_workout(plan, {'workout': SOURCE}); hot(plan)
    assert plan['days'][3]['sessions'][1:] == [ride, lift]
    assert plan['plannedRunMiles'] == 40 and plan['workoutConflict'] is None


def test_conflicted_proposal_is_not_acceptably_marked_as_a_matching_plan(tmp_path, monkeypatch):
    from app.main import _proposal
    from app.store.memory import JsonStore
    from app.services import views
    monkeypatch.setattr(views, 'forecast', synthetic_forecast)
    base = saved_payload(); base['planPreferences']['runDayMiles']['Tuesday'] = 4
    proposal = _proposal(JsonStore(tmp_path/'sample.json', sample=True, base_payload=base).snapshot(), {}, 0)
    assert proposal['requestConflict'] is True
    assert proposal['workoutConflict'] and 'needs review' in proposal['headline']
    assert proposal['plannedRunMiles'] == proposal['targetMiles'] == 40
