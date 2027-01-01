"""Conservative energy comparison: total burn once, only complete intake days."""
from datetime import date, timedelta
import hashlib
import json
import math


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def day_meals(snapshot, day):
    return [n for n in snapshot.notes if not n.get('deleted') and n.get('kind') in ('meal','fueling') and str((n.get('data') or {}).get('occurredAt') or n.get('date',''))[:10] == day]


def intake_fingerprint(snapshot, day):
    return hashlib.sha256(json.dumps(sorted([(n['id'],n.get('data') or {}) for n in day_meals(snapshot,day)], key=lambda n:n[0]),sort_keys=True).encode()).hexdigest()


def energy_view(snapshot):
    end = date.fromisoformat(str(snapshot.as_of)[:10])
    monday = end - timedelta(days=end.weekday())
    wellness = {r['date']:r for r in snapshot.wellness}
    weeks=[]
    for w in range(4):
        start=monday-timedelta(days=7*w); days=[]
        for d in range(7):
            day=(start+timedelta(days=d)).isoformat()
            if day>end.isoformat():continue
            meals=day_meals(snapshot,day)
            values=[number((n.get('data') or {}).get('calories')) for n in meals]
            markers=[n for n in snapshot.notes if not n.get('deleted') and n.get('kind')=='weekly-review' and (n.get('data') or {}).get('intakeCompleteDate')==day]
            marker=max(markers,key=lambda n:n.get('createdAt',''),default={}).get('data',{})
            complete=bool(marker.get('intakeComplete') and marker.get('intakeFingerprint')==intake_fingerprint(snapshot,day) and meals and all(v is not None for v in values))
            row=wellness.get(day,{})
            burn=number(row.get('totalDailyCalories'))
            activities=[a for a in snapshot.activities if a.get('date')==day]
            workout=[number(a.get('calories')) for a in activities]
            intake=sum(v for v in values if v is not None) if any(v is not None for v in values) else None
            eligible=complete and burn is not None and burn>0 and day<end.isoformat()
            days.append({'date':day,'intake':intake,'intakeComplete':complete,'mealCount':len(meals),'burn':burn,'workoutCalories':sum(v for v in workout if v is not None) if any(v is not None for v in workout) else None,'workouts':len(activities),'balance':round(intake-burn) if eligible else None,'status':'complete' if eligible else 'today-in-progress' if day==end.isoformat() else 'intake-incomplete' if not complete else 'burn-unavailable'})
        balances=[d['balance'] for d in days if d['balance'] is not None]
        weeks.append({'start':start.isoformat(),'days':days,'completeDays':len(balances),'balance':sum(balances) if len(balances)==7 else None,'partialBalance':sum(balances) if balances else None})
    return {'weeks':weeks,'basis':'Estimated intake minus Garmin total daily burn. Workout calories are included in total burn and never added again. Only user-confirmed complete intake days before today qualify. Missing data stays unavailable.'}
