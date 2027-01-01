"""Measured workouts. Timed season reps stay timed; distance reps stay distance-led.

Legacy season strings are accepted only when their whole prescription is understood.
Normalization is pure and repeated on read, so saved seasons need no migration.
"""
from __future__ import annotations

import re

MILE = 1609.344
NUMBER = r"\d+(?:\.\d+)?"
PACE = r"(?P<pace>\d{1,2}:[0-5]\d)\s*/mi"
UNIT = r"(?P<unit>minutes?|mins?|seconds?|secs?|miles?|mi|km)"


def pace_seconds(label: str | None) -> float | None:
    values = [int(m) * 60 + int(s) for m, s in re.findall(r"\b(\d{1,2}):([0-5]\d)\b", label or "")]
    return sum(values) / len(values) if values else None


def pace_label(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d} /mi"


def parse(text: str) -> dict | None:
    """Recognize an entire legacy workout; never silently ignore extra instructions."""
    text = text.lower().strip().rstrip(".").replace("–", "-").replace("×", "x")
    notes = []
    warm = cool = 1.0
    prep = re.search(rf",?\s*(?:with\s+)?(?P<w>{NUMBER})\s*mi\s*warm-up\s*(?:,|and)\s*(?P<c>{NUMBER})\s*mi\s*cool-down$", text)
    if prep:
        warm, cool = float(prep['w']), float(prep['c'])
        text = text[:prep.start()].rstrip(', ')
    else:
        prep = re.search(rf",?\s*(?:with\s+)?(?P<n>{NUMBER})\s*mi\s*warm-up\s*and\s*cool-down$", text)
        if prep:
            warm = cool = float(prep['n'])
            notes.append(f"Saved wording is ambiguous: assumed {warm:g} mi warm-up plus {cool:g} mi cool-down when estimating this workout. Review that assumption.")
            text = text[:prep.start()].rstrip(', ')
        else:
            notes.append("Included 1 mi each for warm-up and cool-down in this workout.")
    long = re.fullmatch(rf"(?P<total>{NUMBER})\s*mi(?:\s+long run)?\s+with (?:the )?last (?P<fast>{NUMBER})(?:\s*mi)? at {PACE}", text)
    if long:
        total, fast = float(long['total']), float(long['fast'])
        if prep or not (0 < fast < total <= 30 and 180 <= pace_seconds(long['pace']) <= 1200):
            return None
        return {"kind": "long", "total": total, "fast": fast, "pace": pace_seconds(long['pace']), "notes": []}
    reps = re.fullmatch(rf"(?:(?P<reps>\d+)\s*x\s*)?(?P<amount>{NUMBER})\s*{UNIT}\s+at\s+{PACE}(?:\s*(?:,|with)\s*(?P<recovery>{NUMBER})\s*(?P<recoveryUnit>minutes?|mins?|seconds?|secs?)\s+(?:jog|easy)(?:\s+recover(?:y|ies))?)?", text)
    if not reps:
        return None
    count = int(reps['reps'] or 1)
    amount = float(reps['amount'])
    pace = pace_seconds(reps['pace'])
    recovery = float(reps['recovery'] or 2) * (1 if (reps['recoveryUnit'] or 'min').startswith('sec') else 60)
    if not (1 <= count <= 30 and 0 < amount <= 120 and 180 <= pace <= 1200 and 0 < warm <= 10 and 0 < cool <= 10 and 0 <= recovery <= 1200):
        return None
    if count > 1 and not reps['recovery']:
        notes.append("Included 2 min easy between reps before fitting the day; no recovery after the final rep.")
    return {"kind": "reps", "count": count, "amount": amount, "unit": reps['unit'], "pace": pace,
            "recovery": recovery, "warm": warm, "cool": cool, "notes": notes}


def segment_distance(segment: dict, slowdown: float = 0) -> float:
    if segment.get("targetType") == "time":
        return segment["durationSeconds"] / (segment["paceSecondsPerMile"] * (1 + slowdown / 100)) * MILE
    return segment["distanceMeters"]


def steps(segments: list[dict], slowdown: float = 0) -> list[str]:
    """A time dose remains time-led at every temperature; miles are estimates."""
    result = []
    for segment in segments:
        count, kind = segment['count'], segment['kind']
        distance = segment_distance(segment, slowdown) / MILE
        pace = segment['paceSecondsPerMile'] * (1 + slowdown / 100)
        seconds = round(segment['durationSeconds'] if segment.get('targetType') == 'time' else distance * pace)
        duration = f"{seconds // 60}:{seconds % 60:02d}"
        dose = (f"{seconds // 60} min" if seconds % 60 == 0 else f"{seconds} sec") if segment.get('targetType') == 'time' else f"{distance:.3f} mi"
        estimate = f"about {distance:.2f} mi each" if segment.get('targetType') == 'time' else f"about {duration} each"
        if kind == 'work':
            result.append(f"{count} × {dose} at {pace_label(pace)} ({estimate}{' in this heat' if slowdown else ''}).")
        elif kind == 'recovery':
            result.append(f"Between reps only: {count} × {dose} easy jog ({estimate}). No recovery after the final rep.")
        else:
            label = {'warmup': 'Warm up', 'cooldown': 'Cool down', 'easy': 'Run easy'}[kind]
            result.append(f"{label}: {distance:.3f} mi easy (about {duration}).")
    return result


def apply(session: dict, spec: dict, easy_pace: float) -> None:
    """Fit the optional stock fallback to its day budget, as its original cue allows.

    Season prescriptions use attach/reconcile instead and never enter this fitter.

    All distances are scaled together, then quantized to .001 mi so the displayed
    component sum agrees with the card (to its .1 mi precision). No hidden extras.
    """
    budget = float(session.get('distanceMeters') or 0) / MILE
    def segment(kind, distance, pace, count=1):
        return {'kind': kind, 'count': count, 'distanceMeters': distance * MILE, 'paceSecondsPerMile': pace}
    notes = list(spec['notes'])
    if spec['kind'] == 'long':
        segments = [segment('easy', spec['total'] - spec['fast'], easy_pace), segment('work', spec['fast'], spec['pace'])]
    else:
        amount, unit = spec['amount'], spec['unit']
        distance = amount / 1.609344 if unit == 'km' else amount if unit.startswith('mi') and not unit.startswith('min') else amount * (1 if unit.startswith('sec') else 60) / spec['pace']
        segments = [segment('warmup', spec['warm'], easy_pace), segment('work', distance, spec['pace'], spec['count'])]
        if spec['count'] > 1 and spec['recovery']:
            segments.append(segment('recovery', spec['recovery'] / easy_pace, easy_pace, spec['count'] - 1))
        segments.append(segment('cooldown', spec['cool'], easy_pace))
    requested = sum(s['distanceMeters'] * s['count'] for s in segments) / MILE
    scale = min(1.0, budget / requested)
    if scale < .999:
        notes.append(f"Source totals about {requested:.1f} mi. All segments scaled to {scale:.0%} to fit the {budget:.1f} mi day; week and long-run allocations unchanged.")
    if budget < 1:
        segments = [segment('easy', budget, easy_pace)]
        notes.append("This allocation is too short for the key session; run it all easy.")
    else:
        for s in segments:
            s['distanceMeters'] = int(s['distanceMeters'] / MILE * scale * 1000) / 1000 * MILE
        used = sum(s['distanceMeters'] * s['count'] for s in segments) / MILE
        remainder = budget - used
        if spec['kind'] == 'long':
            segments[0]['distanceMeters'] += remainder * MILE
        else:
            segments[-1]['distanceMeters'] += remainder * MILE
    session['workoutSegments'] = segments
    session['workoutSteps'] = steps(segments)
    session['workoutNote'] = ' '.join(notes + ["Preparation and recovery included. Times are estimates; keep the distances and allow more time in heat."])
    session['paceLabel'] = pace_label(spec['pace']) if any(s['kind'] == 'work' for s in segments) else pace_label(easy_pace)
    session.pop('heatPaceLabel', None)
    session.pop('heatWorkoutSteps', None)


# Rebalancing can shorten only single, unpinned easy runs, never below one mile.
MIN_EASY_METERS = MILE
MAX_DAY_METERS = 20 * MILE


def _segments(spec: dict, easy: float, allocation: float) -> list[dict] | None:
    def distance(kind, miles, pace, count=1):
        return {"kind": kind, "count": count, "targetType": "distance", "distanceMeters": miles * MILE, "paceSecondsPerMile": pace}
    def timed(kind, seconds, pace, count):
        return {"kind": kind, "count": count, "targetType": "time", "durationSeconds": seconds,
                "distanceMeters": seconds / pace * MILE, "paceSecondsPerMile": pace}
    if spec['kind'] == 'long':
        # The existing long-run target is protected; preserve the faster dose only if it fits.
        if spec['fast'] * MILE >= allocation:
            return None
        return [distance('easy', allocation / MILE - spec['fast'], easy), distance('work', spec['fast'], spec['pace'])]
    amount, unit = spec['amount'], spec['unit']
    if unit.startswith('min') or unit.startswith('sec'):
        work = timed('work', amount * (60 if unit.startswith('min') else 1), spec['pace'], spec['count'])
    else:
        work = distance('work', amount / 1.609344 if unit == 'km' else amount, spec['pace'], spec['count'])
    segments = [distance('warmup', spec['warm'], easy), work]
    if spec['count'] > 1 and spec['recovery']:
        segments.append(timed('recovery', spec['recovery'], easy, spec['count'] - 1))
    segments.append(distance('cooldown', spec['cool'], easy))
    return segments


def attach(plan: dict, session: dict, spec: dict, easy: float, source: str) -> None:
    session['seasonWorkout'] = {'spec': spec, 'easyPace': easy, 'source': source}
    for day in plan['days']:
        for item in day['sessions']:
            if item.get('sport') == 'running' and item.get('status') == 'planned' and not item.get('race'):
                item.setdefault('allocationDistanceMeters', item['distanceMeters'])
    reconcile(plan)


def reconcile(plan: dict, slowdowns: dict[str, float] | None = None) -> None:
    """Recompute a season workout and its week transactionally from original allocations.

    No saved preferences/records change. A conflict keeps the allocated run easy
    and exposes the complete source workout and mileage tradeoff for review.
    """
    rows = [(d, s) for d in plan.get('days', []) for s in d.get('sessions', [])]
    targets = [(d, s) for d, s in rows if s.get('seasonWorkout')]
    if not targets:
        return
    slowdowns = slowdowns or {}
    prefs = plan.get('preferences') or {}
    def pinned(day):
        return day['date'] in (prefs.get('datedRunMiles') or {}) or day['weekday'] in (prefs.get('runDayMiles') or {})
    for _, session in rows:
        if 'allocationDistanceMeters' in session:
            session['distanceMeters'] = session['allocationDistanceMeters']
            session.pop('workoutRebalanceNote', None)
    plan['workoutConflict'] = None
    for day, session in targets:
        data = session['seasonWorkout']; spec, easy = data['spec'], data['easyPace']
        allocated = session['allocationDistanceMeters']
        slowdown = max(0, slowdowns.get(day['date']) or 0)
        segments = _segments(spec, easy, allocated)
        requested = sum(segment_distance(s, slowdown) * s['count'] for s in segments) if segments else spec.get('fast', 0) * MILE
        reason = None
        if segments is None:
            reason = 'the faster section does not fit inside the protected long-run distance'
        elif pinned(day) and requested > allocated + 1:
            reason = f"the day is pinned to {allocated / MILE:.1f} mi"
        elif requested + sum(s.get('distanceMeters', 0) for s in day['sessions'] if s is not session and s.get('sport') == 'running') > MAX_DAY_METERS + 1 and spec['kind'] != 'long':
            reason = 'the workout exceeds the 20-mile daily safety limit'
        # When the complete workout is smaller than the allocation, explicitly finish
        # the remaining distance easy; never lengthen or shrink the intended reps.
        if segments and requested < allocated:
            extra = allocated - requested
            if spec['kind'] == 'long':
                segments[0]['distanceMeters'] += extra
            else:
                segments[-1]['distanceMeters'] += extra
            requested = allocated
        total = sum(s.get('distanceMeters', 0) for _, s in rows if s.get('sport') == 'running' and not s.get('race'))
        excess = max(0, total - allocated + requested - plan['targetMiles'] * MILE)
        donors = []
        for other_day, other in rows:
            running = [s for s in other_day['sessions'] if s.get('sport') == 'running']
            if (other is session or other.get('seasonWorkout') or other_day['relation'] == 'past' or pinned(other_day)
                or other.get('status') != 'planned' or other.get('sport') != 'running' or other.get('race')
                or len(running) != 1 or any(s.get('status') == 'done' for s in other_day['sessions'])
                or not other.get('title', '').startswith(('Easy', 'Recovery'))):
                continue
            # The stock optional-strides cue is at mile 3; preserve that room.
            floor = 3 * MILE if 'strides' in other.get('title', '').lower() else MIN_EASY_METERS
            capacity = max(0, other['distanceMeters'] - floor)
            if capacity:
                donors.append((other, capacity))
        capacity = sum(c for _, c in donors)
        if excess > capacity + 1 and reason is None:
            reason = f"another {(excess - capacity) / MILE:.1f} mi cannot be freed from compatible easy runs without changing protected sessions"
        notes = list(spec['notes'])
        if reason:
            message = (f"Season workout not scheduled: {data['source']}. It needs about {requested / MILE:.1f} mi, but {reason}. "
                       'The allocated run stays easy; review the workout or allocations with Coach. Timed reps have not been shortened.')
            session['title'] = 'Easy run · workout needs review'
            session['effort'] = 'easy'
            segments = [{'kind': 'easy', 'count': 1, 'targetType': 'distance', 'distanceMeters': allocated, 'paceSecondsPerMile': easy}]
            session['paceLabel'] = pace_label(easy)
            plan['workoutConflict'] = message
            notes.append(message)
        else:
            session['title'] = 'Long run' if spec['kind'] == 'long' else 'Workout'
            session.pop('effort', None)
            for donor, available in donors:
                cut = excess * available / capacity if capacity and excess else 0
                if cut > 0:
                    donor['distanceMeters'] -= cut
                    donor['workoutRebalanceNote'] = f"Reduced from {donor['allocationDistanceMeters'] / MILE:.1f} to {donor['distanceMeters'] / MILE:.1f} mi to accommodate the complete season workout."
            session['distanceMeters'] = requested
            for segment in segments:
                if segment.get('targetType') == 'time':
                    segment['distanceMeters'] = segment_distance(segment, slowdown)
            session['paceLabel'] = pace_label(spec['pace'])
            notes.append(f"Complete workout: about {requested / MILE:.1f} mi including preparation and recoveries. "
                         + (f"Freed {excess / MILE:.1f} mi from unpinned easy runs; long run and done sessions unchanged. " if excess > 1 else '')
                         + 'Timed reps and recoveries keep their duration in heat; their miles are estimates.')
        session['workoutSegments'] = segments
        session['workoutSteps'] = steps(segments)
        session['workoutNote'] = ' '.join(notes)
        if day['relation'] == 'today':
            plan['headline'] = ('Easy today. The season workout needs review.' if reason else
                                'Long run today. Keep the faster section controlled.' if spec['kind'] == 'long' else
                                'Workout today. Keep the reps controlled.')
            plan['dek'] = notes[-1]
    actual = sum(s.get('distanceMeters', 0) for _, s in rows if s.get('sport') == 'running' and not s.get('race')) / MILE
    plan['plannedRunMiles'] = round(actual, 1)
    plan['unscheduledMiles'] = round(max(0, plan['targetMiles'] - actual), 1)
    plan['overTargetMiles'] = round(max(0, actual - plan['targetMiles']), 1)
    plan['scheduleNote'] = ('Workout needs review. ' if plan['workoutConflict'] else 'Complete season workout included. ') + f"Scheduled {actual:.1f} mi of the {plan['targetMiles']:.1f}-mi target."
    if plan['unscheduledMiles']:
        plan['scheduleNote'] += f" {plan['unscheduledMiles']:.1f} mi remains unscheduled."
    if plan['overTargetMiles']:
        plan['scheduleNote'] += f" {plan['overTargetMiles']:.1f} mi exceeds the target; review existing allocations."
    if plan['workoutConflict']:
        plan['scheduleNote'] += ' ' + plan['workoutConflict']
