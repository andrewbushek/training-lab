from copy import deepcopy
from datetime import date
import json
from app.domain.session_evidence import evidence
from app.domain import verdict
from app.domain.plan import _session_from_activity, _is_quality, build_plan, pace_anchors
from app.services.coach import build_context, build_runs_context
from app.store.memory import Snapshot


def actual(intervals=True, hr=True):
    # Made up: easy on average, with three hard blocks inside.
    row={"id":"synthetic", "sport":"running", "date":"2026-12-22", "distanceMeters":6.8*1609.344,
         "durationSeconds":3600, "pacePerKmSeconds":529/1.609344, "trainingLoad":118,
         "verdict":{"source":"coach", "version":1, "kind":"easy", "hard":False, "summary":"Around easy pace."}}
    pattern=([390]*60+[265]*40+[400]*8+[265]*40+[400]*8+[265]*40+[390]*45) if intervals else [315]*241
    row['series']=[{"t":i*15000, "pace":pace, **({"hr":170 if pace==265 else 140} if hr else {})} for i,pace in enumerate(pattern)]
    return row


def test_mixed_workout_is_quality_even_with_easy_overall_average():
    row=actual();e=evidence(row)
    assert e['hard'] is True and e['intervalCount']==3 and e['workMinutes']==30
    assert verdict.verdict_of(row)['kind']=='workout'
    assert _is_quality(row)
    card=_session_from_activity(row)
    assert card['title']=='Workout' and card['effort']=='hard' and '30 min' in card['purpose']
    assert row['verdict']['kind']=='easy'  # read projection does not rewrite stored records


def test_steady_easy_is_not_relabelled_and_short_strides_are_not_quality():
    row=actual(False)
    assert evidence(row)['structure']=='steady' and evidence(row)['hard'] is None
    assert verdict.verdict_of(row)['kind']=='easy' and not _is_quality(row)
    for i in (100,130,160):row['series'][i]['pace']=220
    assert evidence(row)['intervalCount']==0 and not _is_quality(row)


def test_heat_stress_is_recovery_demand_not_assumed_intervals():
    row=actual(False);row.update(aerobicTe=4.5, tempC=33, dewPointC=24)
    assert evidence(row)['hard'] is True and evidence(row)['structure']=='high-training-effect'
    assert _is_quality(row) and 'training effect' in _session_from_activity(row)['purpose']
    # Heat alone, or uncalibrated HR alone, is not proof of hard effort.
    row.pop('aerobicTe');row['avgHr']=175
    assert evidence(row)['hard'] is None


def test_missing_evidence_is_unknown_and_model_cannot_persist_average_based_easy():
    row=actual();row.pop('series')
    assert verdict.verdict_of(row)['kind']=='unknown'
    guessed=verdict.RunVerdict(id='synthetic',kind='easy',hard=False,summary='Easy from average')
    saved=verdict.stamped(guessed,'now',row)
    assert saved['kind']=='unknown' and saved['hard'] is None
    assert not verdict.needs_read({**row,'verdict':saved})
    enriched=actual();enriched['verdict']=saved
    assert verdict.needs_read(enriched) and verdict.verdict_of(enriched)['hard']


def test_interval_pattern_without_hr_is_exposed_but_not_claimed_confirmed():
    e=evidence(actual(hr=False))
    assert e['intervalCount']==3 and e['hard'] is None and e['needsEffortConfirmation']


def test_user_correction_wins_in_both_directions():
    row=actual();row['verdict']=verdict.overruled(row,False,'now')
    assert not _is_quality(row) and evidence(row)['basis']=='athlete'
    row['verdict']=verdict.overruled(row,True,'now')
    assert _is_quality(row) and verdict.verdict_of(row)['source']=='you'


def test_both_coach_paths_receive_bounded_numeric_actual_evidence():
    row=actual();row.update(name='PRIVATE PLACE',notes='PRIVATE NOTE',startLat=42)
    context=build_context(Snapshot({'asOf':'2026-12-22','athlete':{},'activities':[row]},sample=True))
    sent=context['recentActivities'][0]
    assert sent['hard'] is True and sent['actualSession']['intervalCount']==3 and sent['trainingLoad']==118
    runs=build_runs_context([row],{'synthetic'},{},{},date(2026,12,22))
    assert runs['runs'][0]['actualSession']==sent['actualSession']
    assert 'PRIVATE' not in json.dumps(context)+json.dumps(runs)
    assert not sent['actualSession']['plannedSessionUsedAsProof'] and not sent['actualSession']['zonesAvailable']


def plan(rows,as_of=date(2026,12,22)):
    return build_plan(as_of=as_of,activities=rows,load_today=None,recovery=None,anchors=pace_anchors([],10800),goal_seconds=10800,pr_comparison=None,mileage_miles=40)


def test_quality_day_counts_for_week_without_claiming_prescribed_completion():
    row=actual();result=plan([row])
    assert not any('Threshold' in s['title'] for d in result['days'] for s in d['sessions'] if s['status']=='planned')
    easy=plan([actual(False)])
    assert any('Threshold' in s['title'] for d in easy['days'] for s in d['sessions'] if s['status']=='planned')
    assert 'planned workout' in verdict.verdict_of(row)['reason']


def test_unknown_recent_effort_is_not_silently_assumed_easy_for_new_quality():
    row=actual();row.pop('series')
    result=plan([row]);assert 'effort is unconfirmed' in result['scheduleNote']
    for d in result['days']:
        for s in d['sessions']:
            if 'Threshold' in s['title']: assert 'perceived effort' in s['workoutNote']


def test_irregular_sampling_and_noise_cannot_fabricate_intervals():
    row=actual();row['series']=row['series'][::20]
    assert evidence(row)['hard'] is None
    row=actual();row['series']=[{'t':float('nan'),'pace':float('inf')},'bad']
    json.dumps(evidence(row),allow_nan=False)


def test_native_laps_keep_duration_and_are_not_claimed_kilometres():
    from app.garmin.map import map_splits
    row=actual();row.pop('series')
    chunks=[(900,350,140),(600,235,170),(120,370,140),(600,235,170),(120,370,140),(600,235,170),(660,350,140)]
    row['splits']=map_splits({'lapDTOs':[{'duration':seconds,'distance':seconds/pace*1000,'averageHR':hr} for seconds,pace,hr in chunks]})
    row['splitsSource']='laps'
    assert evidence(row)['intervalCount']==3 and evidence(row)['hard']
    facts=verdict.run_facts(row,True)
    assert 'lapPacesPerMile' in facts and 'kilometreSplitPacesPerMile' not in facts


def test_model_easy_answer_cannot_override_confirmed_actual_intervals():
    row=actual()
    answer=verdict.RunVerdict(id=row['id'],kind='easy',hard=False,summary='Slow average')
    stamped=verdict.stamped(answer,'now',row)
    assert stamped['kind']=='workout' and stamped['hard']
    assert not verdict.needs_read({**row,'verdict':stamped})


def test_previous_week_quality_respects_spacing_without_banning_next_week_quality():
    row=actual();row['date']='2026-12-27'
    result=plan([row],date(2026,12,28))
    quality=[d['date'] for d in result['days'] for s in d['sessions'] if 'Threshold' in s['title']]
    assert quality and all(date.fromisoformat(d)>date(2026,12,28) for d in quality)


def test_steady_pace_without_hr_is_not_confidently_easy():
    row=actual(False,hr=False)
    assert verdict.verdict_of(row)['kind']=='unknown'


def test_confirming_an_unknown_run_easy_replaces_uncertainty_text():
    row=actual();row.pop('series');row['verdict']={'kind':'unknown','hard':None,'source':'coach','summary':'Effort unconfirmed.'}
    corrected=verdict.overruled(row,False,'now')
    assert corrected['kind']=='easy' and corrected['summary']=='You marked this as an easy run.'
