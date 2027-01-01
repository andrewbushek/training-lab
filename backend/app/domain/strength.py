"""Strength training for a distance runner. Rules, not a model or provider call.

Why the regimen looks like this
-------------------------------
- Two sessions a week. Heavier, low-repetition lifting two or three times a
  week improves running economy and late-race form in trained distance runners
  without adding much fatigue, as long as it is placed around the key runs.
  Session A is lower-body strength (a squat pattern, a hip hinge and straight-
  and bent-knee calf raises). Session B is single-leg strength, upper-body push
  and pull, side-hip stability and anti-rotation core. An optional third
  session is light: calves, hips and core, about 20 minutes.
- Effort, not kilograms. The app cannot know what the athlete can lift, so
  every lift has an effort cue ("leave 2 good reps in the tank") and the
  athlete picks the weight that matches it.
- Four-week blocks, counted from a fixed Monday so any week's place in the
  block is deterministic: week 1 settles in (2 working sets), week 2 adds a
  set, week 3 adds a little weight, week 4 is easier (back to 2 sets, lighter).
- Training phase wins over the block: race week and the week after a race get
  one short light session; the two to three weeks before a race are
  maintenance (2 sets, lighter, no third session); any day within a week of
  the race gets the light session only; the final three days before a race and
  the race day itself get no lifting.

Placement ("keep hard days hard and easy days easy")
----------------------------------------------------
Never on a full-rest day, the long-run day, the day before a long run or hard
session, the day after the long run or a hard session, or the day after last
week's long/hard/strength Sunday. Never two lifting days in a row, and at
least one full rest day always stays free. A non-run (Open) day is preferred.
When none fits, lifting goes on a hard-run day (run first, lift later) and then
on an easy-run day (run first, lift later). Preferred lifting days are used
first when they pass the same rules. Logged sessions and past days never change.
"""

from __future__ import annotations

from datetime import date, timedelta
from itertools import combinations

EQUIPMENT = ("bodyweight", "dumbbells", "gym")
# A Monday. Block weeks count from here so the same week always gets the same
# place in the four-week block, on every device and every rebuild.
BLOCK_EPOCH = date(2024, 1, 1)
# A run counts as a long run from 13 miles, or when it is titled long.
LONG_RUN_MILES = 13
LONG_RUN_METERS = LONG_RUN_MILES * 1609.344
HARD_WORDS = ("long", "threshold", "tempo", "interval", "goal-pace")

SAFETY_NOTE = (
    "Effort guidance, not a prescription, and not a medical or injury assessment. You choose the weight: "
    "use one that matches the effort cue and lets every rep look the same. Stop for sharp or worsening pain, "
    "dizziness or chest symptoms. New to lifting? Do one set of each for the first two weeks and learn the "
    "movement before adding weight. Get professional advice for an injury or a health condition."
)

WARMUP_STEPS = [
    "5 minutes easy on a bike, rower or a brisk walk (or straight after your run).",
    "Leg swings, 10 forward-and-back and 10 side-to-side on each leg.",
    "10 bodyweight squats, 10 glute bridges and 10 calf raises.",
    "1 or 2 light practice sets of the first lift before your working sets.",
]
LIGHT_WARMUP_STEPS = [
    "3 to 5 minutes of easy walking or easy cycling.",
    "Leg swings, 10 each direction on each leg.",
]

# Plain-words effort cue for the main lifts in each week of the block.
BLOCK = {
    1: {"sets": 2, "effort": "Leave 3 good reps in the tank.",
        "label": "Week 1 of 4: settle in. Two working sets of the main lifts."},
    2: {"sets": 3, "effort": "Leave 2 to 3 good reps in the tank.",
        "label": "Week 2 of 4: one more set on the main lifts."},
    3: {"sets": 3, "effort": "Leave 2 good reps in the tank. Go a little heavier than last week if every rep looked the same.",
        "label": "Week 3 of 4: the heaviest week. Same sets, a little more weight if last week felt solid."},
    4: {"sets": 2, "effort": "Leave 4 good reps in the tank. Use about your week 1 weight.",
        "label": "Week 4 of 4: an easier week so the work sinks in. Fewer sets, lighter weight."},
}
ACCESSORY_EFFORT = "Slow and controlled. Stop a couple of reps before your form slips."
LIGHT_EFFORT = "Very easy. Finish feeling looser, not tired."

# Per-exercise variants by equipment: (name, reps, rest seconds).
# "work" is a rough seconds-per-set estimate used only for session length.
LIBRARY = {
    "squat": {
        "variants": {"gym": ("Barbell back squat", "5–6", 120), "dumbbells": ("Goblet squat", "8", 90),
                     "bodyweight": ("Slow bodyweight squat (3 seconds down)", "12–15", 60)},
        "cue": "Feet about shoulder-width, sit down between your heels, knees track over your toes.",
        "why": "Strong quads and glutes absorb landing forces and help hold your form late in a marathon.",
        "main": True, "work": 45,
    },
    "hinge": {
        "variants": {"gym": ("Romanian deadlift (barbell)", "6–8", 120), "dumbbells": ("Dumbbell Romanian deadlift", "8", 90),
                     "bodyweight": ("Single-leg Romanian deadlift, a hand on a wall", "8 each side", 60)},
        "cue": "Soft knees, push your hips back with a flat back until you feel the hamstrings, then stand tall.",
        "why": "Hamstrings and glutes drive you forward; a strong hinge helps protect the hamstrings and lower back on long runs.",
        "main": True, "work": 45,
    },
    "calf": {
        "variants": {"gym": ("Standing calf raise (machine or holding a dumbbell)", "10–12", 60),
                     "dumbbells": ("Single-leg calf raise off a step, holding a dumbbell", "10 each side", 60),
                     "bodyweight": ("Single-leg calf raise off a step", "12–15 each side", 45)},
        "cue": "Straight knee. All the way up, pause, then lower slowly for 3 seconds.",
        "why": "Your calves take several times your bodyweight every stride; stronger calves help guard the Achilles.",
        "main": False, "work": 60,
    },
    "soleus": {
        "variants": {"gym": ("Seated calf raise (machine)", "12–15", 60),
                     "dumbbells": ("Seated calf raise, dumbbells on your knees", "12–15", 60),
                     "bodyweight": ("Bent-knee calf raise off a step", "12–15 each side", 45)},
        "cue": "Knees bent. Full range, slow on the way down.",
        "why": "The soleus does more work than any other lower-leg muscle in running and is easy to neglect.",
        "main": False, "work": 45,
    },
    "deadbug": {
        "variants": {key: ("Dead bug", "6 each side", 45) for key in EQUIPMENT},
        "cue": "Low back gently pressed down; reach slowly and breathe out as you reach.",
        "why": "A steady trunk keeps leg power going forward instead of leaking into a wobbly torso.",
        "main": False, "work": 45,
    },
    "split": {
        "variants": {"gym": ("Rear-foot-elevated split squat (dumbbells or barbell)", "6–8 each side", 90),
                     "dumbbells": ("Rear-foot-elevated split squat, holding dumbbells", "8 each side", 90),
                     "bodyweight": ("Rear-foot-elevated split squat", "10 each side", 60)},
        "cue": "Back foot on a bench, front knee tracks over the toes, go down under control.",
        "why": "Running is one single-leg landing after another; this builds each leg's strength and balance on its own.",
        "main": True, "work": 75,
    },
    "push": {
        "variants": {"gym": ("Bench press (barbell or dumbbells)", "6–8", 90),
                     "dumbbells": ("Dumbbell floor press", "8–10", 90),
                     "bodyweight": ("Push-up (hands on a bench if needed)", "6–12", 60)},
        "cue": "Shoulder blades set back and down, lower under control.",
        "why": "A stronger upper body holds your posture and arm swing when you tire.",
        "main": True, "work": 45,
    },
    "pull": {
        "variants": {"gym": ("Seated cable row or lat pulldown", "8–10", 90),
                     "dumbbells": ("One-arm dumbbell row", "8–10 each side", 90),
                     "bodyweight": ("Prone Y and W raise, lying face down", "8–10", 60)},
        "cue": "Lead with the elbow and squeeze the shoulder blade back; no shrugging.",
        "why": "Balances the pushing work and keeps your upper back from rounding on long runs.",
        "main": True, "work": 45,
    },
    "hip": {
        "variants": {"gym": ("Standing cable hip abduction", "12 each side", 45),
                     "dumbbells": ("Side-lying leg raise, toes slightly down", "12 each side", 45),
                     "bodyweight": ("Side-lying leg raise, toes slightly down", "12 each side", 45)},
        "cue": "Small, slow movement from the side of the hip; keep the pelvis still.",
        "why": "Strong side-hip muscles keep your pelvis level and knees tracking straight, a common weak spot for runners.",
        "main": False, "work": 75,
    },
    "antirotation": {
        "variants": {"gym": ("Cable Pallof press", "8 each side", 45),
                     "dumbbells": ("Side plank (from the knees if needed)", "20–30 seconds each side", 45),
                     "bodyweight": ("Side plank (from the knees if needed)", "20–30 seconds each side", 45)},
        "cue": "Ribs down, hips square, breathe normally. Stop when your position changes.",
        "why": "Resisting twist and side-bend keeps your energy going forward, not side to side.",
        "main": False, "work": 75,
    },
    "bridge": {
        "variants": {key: ("Glute bridge", "10–12", 30) for key in EQUIPMENT},
        "cue": "Squeeze the glutes at the top and pause for a second.",
        "why": "Wakes up the glutes without tiring your legs.",
        "main": False, "work": 40,
    },
    "calfboth": {
        "variants": {key: ("Calf raise, straight knee then bent knee", "12 of each", 30) for key in EQUIPMENT},
        "cue": "Slow on the way down; hold a support for balance.",
        "why": "Keeps the calves and Achilles used to load between harder sessions.",
        "main": False, "work": 60,
    },
    "birddog": {
        "variants": {key: ("Bird dog", "6 each side", 30) for key in EQUIPMENT},
        "cue": "Slow reach, keep your back still like a tabletop.",
        "why": "Gentle trunk control that carries over to steady running form.",
        "main": False, "work": 45,
    },
    "sideplank": {
        "variants": {key: ("Side plank (from the knees if needed)", "20 seconds each side", 30) for key in EQUIPMENT},
        "cue": "Straight line from head to knees or feet; stop when your position changes.",
        "why": "Side-hip and trunk strength that keeps your pelvis level.",
        "main": False, "work": 45,
    },
    "pushup": {
        "variants": {key: ("Push-up (hands on a bench or wall to make it easy)", "8", 30) for key in EQUIPMENT},
        "cue": "Easy angle, smooth reps.",
        "why": "Keeps the upper body involved without adding fatigue.",
        "main": False, "work": 30,
    },
}

TEMPLATES = {
    "lower": {"title": "Lower-body strength", "moves": ["squat", "hinge", "calf", "soleus", "deadbug"],
              "purpose": "Squat, hinge and calves: the leg strength that keeps your stride powerful and your form steady late in a long run."},
    "single": {"title": "Single-leg, upper body + core", "moves": ["split", "push", "pull", "hip", "antirotation"],
               "purpose": "One leg at a time, plus upper-body push and pull and side-hip and core stability for posture and a level pelvis."},
    "light": {"title": "Light strength: calves, hips + core", "moves": ["bridge", "calfboth", "birddog", "sideplank", "pushup"],
              "purpose": "A short, easy session to stay in the habit. It should leave you feeling looser, not tired."},
}
ROTATION = ("lower", "single", "light")


def block_week(monday: date, race_date: date | None = None) -> int:
    """1 to 4: build, add a set, go a bit heavier, then an easier week.

    With an upcoming race the blocks count back from it, so the heaviest week
    (3) is the last one before the taper and the easier weeks fall four, eight
    and twelve weeks earlier. The taper itself covers the final two to three
    weeks. With no race ahead, blocks follow the calendar instead, so the
    answer is still the same on every rebuild.
    """
    if race_date is not None:
        weeks_to_race = (race_date - monday).days // 7
        if weeks_to_race >= 3:
            return (2 - (weeks_to_race - 3)) % 4 + 1
    return ((monday - BLOCK_EPOCH).days // 7) % 4 + 1


def strength_phase(monday: date, *, week_feel: str = "normal", race_date: date | None = None) -> str:
    """The most conservative phase that applies to this week."""
    offset = (race_date - monday).days if race_date else None
    if offset is not None and 0 <= offset <= 6:
        return "race-week"
    if offset is not None and -7 <= offset <= -1:
        return "post-race"
    if week_feel in {"recovery", "sharpening"}:
        return "light"
    if offset is not None and 7 <= offset <= 20:
        return "taper"
    return "easier" if block_week(monday, race_date) == 4 else "build"


def _phase_label(phase: str, week: int, race_days: int | None) -> str:
    if phase == "race-week":
        return "Race week: one short, easy session early in the week, nothing in the last three days. Strength is already built."
    if phase == "post-race":
        return "After your race: one short, easy session at most. Let the legs recover first."
    if phase == "light":
        return "Lighter week: one short, easy session at most."
    if phase == "taper":
        return f"Taper, race in {race_days} days: keep lifting to hold strength, with fewer sets and lighter weight. No heavy legs in the final week."
    return BLOCK[week]["label"]


def _dose(phase: str, week: int) -> dict:
    if phase in {"race-week", "post-race", "light"}:
        return {"main_sets": 1, "accessory_sets": 1, "effort": LIGHT_EFFORT}
    if phase == "taper":
        return {"main_sets": 2, "accessory_sets": 2, "effort": BLOCK[4]["effort"]}
    return {"main_sets": BLOCK[week]["sets"], "accessory_sets": 2, "effort": BLOCK[week]["effort"]}


def _minutes(exercises: list[dict], warmup_minutes: int, light: bool) -> int:
    """Rounded to 5 minutes: full sessions 30 to 45, light sessions 15 to 25."""
    seconds = warmup_minutes * 60 + sum(e["sets"] * (e["_work"] + e["restSeconds"]) for e in exercises)
    low, high = (15, 25) if light else (30, 45)
    return max(low, min(high, 5 * round(seconds / 300)))


def strength_workout(index: int | str, equipment: str, light: bool, *, phase: str = "build", week: int = 1) -> dict:
    """One session. index 0/1/2 (or a template name) picks lower / single-leg+upper / light."""
    template = index if isinstance(index, str) else ROTATION[index % len(ROTATION)]
    if light:
        template = "light"
    equipment = equipment if equipment in EQUIPMENT else "bodyweight"
    dose = _dose("light" if light else phase, week)
    light_session = template == "light"
    exercises = []
    for key in TEMPLATES[template]["moves"]:
        move = LIBRARY[key]
        name, reps, rest = move["variants"][equipment]
        if light_session:
            sets = 1 if light else 2
            effort = LIGHT_EFFORT
        else:
            sets = dose["main_sets"] if move["main"] else dose["accessory_sets"]
            effort = dose["effort"] if move["main"] else ACCESSORY_EFFORT
        exercises.append({"name": name, "sets": sets, "reps": reps, "cue": move["cue"], "effort": effort,
                          "restSeconds": rest, "why": move["why"], "_work": move["work"]})
    warmup = LIGHT_WARMUP_STEPS if light_session else WARMUP_STEPS
    minutes = _minutes(exercises, 4 if light_session else 7, light_session)
    for exercise in exercises:
        exercise.pop("_work")
    overall = "Easy, about 3/10. Finish feeling looser, not tired." if light_session else (
        f"Main lifts: {dose['effort'][0].lower()}{dose['effort'][1:]} You pick the weight; no rep should be a grind.")
    return {
        "sport": "strength", "title": TEMPLATES[template]["title"], "template": template,
        "purpose": TEMPLATES[template]["purpose"],
        "distanceMeters": 0, "paceLabel": None, "status": "planned",
        "durationMinutes": minutes, "effort": overall, "equipment": equipment,
        "warmup": " ".join(warmup), "warmupSteps": list(warmup),
        "restSeconds": max(e["restSeconds"] for e in exercises), "exercises": exercises,
        "safetyNote": SAFETY_NOTE,
    }


def _is_hard(row: dict, actual_hard_dates: set[str]) -> bool:
    return row["date"] in actual_hard_dates or any(
        s["sport"] == "running" and ((s.get("distanceMeters") or 0) >= LONG_RUN_METERS or any(word in s["title"].lower() for word in HARD_WORDS))
        for s in row["sessions"])


def _is_long(row: dict) -> bool:
    """A run titled long, or any run of 13+ miles that is not a quality session."""
    def long(s: dict) -> bool:
        title = s["title"].lower()
        if "long" in title:
            return True
        quality = any(word in title for word in HARD_WORDS)
        return (s.get("distanceMeters") or 0) >= LONG_RUN_METERS and not quality
    return any(s["sport"] == "running" and long(s) for s in row["sessions"])


def fill_strength(days: list[dict], *, requested: int, equipment: str, full_rest: set[str],
                  week_feel: str, forced_recovery: bool, available: set[str], run_day_miles: dict,
                  prior_day_busy: bool = False, actual_hard_dates: set[str] | None = None,
                  preferred_days: list[str] | None = None, race_date: date | None = None) -> dict:
    monday = date.fromisoformat(days[0]["date"])
    week = block_week(monday, race_date)
    phase = strength_phase(monday, week_feel=week_feel, race_date=race_date)
    race_days = (race_date - monday).days if race_date else None
    info = {"requested": requested, "scheduled": 0, "logged": 0, "equipment": equipment, "notes": [],
            "phase": phase, "blockWeek": week, "phaseLabel": _phase_label(phase, week, race_days), "days": []}
    if not requested:
        info["phase"] = "off"
        info["phaseLabel"] = ""
        info["notes"] = ["Strength suggestions are off. Turn on two sessions a week and the plan will place them around your runs."]
        return info
    if forced_recovery:
        info["phase"] = "paused"
        info["phaseLabel"] = "Lifting is paused this week while recovery or load flags reduce the plan."
        info["notes"] = ["Strength is not added while recovery or load flags are reducing this week. The flags are guidance, not a medical assessment."]
        return info
    light = phase in {"race-week", "post-race", "light"}
    cap = min(requested, 1 if light else 2 if phase in {"taper", "easier"} else 3)
    actual_hard = actual_hard_dates or set()
    hard = {i for i, row in enumerate(days) if _is_hard(row, actual_hard)}
    long = {i for i in hard if _is_long(days[i])}
    rest_days = [i for i, row in enumerate(days) if all(s["sport"] == "rest" for s in row["sessions"])]
    existing = [i for i, row in enumerate(days) if any(s["sport"] == "strength" for s in row["sessions"])]
    preferred = set(preferred_days or [])

    def blocked(i: int) -> str | None:
        """Why day i cannot take a lift, or None when it can."""
        row = days[i]
        day = date.fromisoformat(row["date"])
        if row["relation"] == "past" or any(s.get("status") == "done" for s in row["sessions"]):
            return "it is already past or logged"
        if row["weekday"] in full_rest:
            return "it is a full rest day"
        if i in long:
            return "it is the long run day"
        if i + 1 in hard or (i == 6 and run_day_miles.get("Monday", 0) >= LONG_RUN_MILES):
            return "it is the day before a long run or hard session"
        if i - 1 in hard or (i == 0 and prior_day_busy):
            return "it is the day after a long run or hard session"
        if race_date and (0 <= (race_date - day).days <= 3 or 0 < (day - race_date).days <= 3):
            return "it is too close to your race"
        if any(abs(i - j) <= 1 for j in existing):
            return "it is next to a logged lifting day"
        sessions = row["sessions"]
        if all(s["sport"] == "rest" for s in sessions):
            return None if row["weekday"] not in available else "it is a run day with no run planned"
        if all(s["sport"] == "running" and s.get("status") == "planned" for s in sessions):
            return None
        return "it already has other training"

    def kind(i: int) -> int:
        """0 = no run that day, 1 = after a hard run, 2 = after an easy run."""
        if all(s["sport"] == "rest" for s in days[i]["sessions"]):
            return 0
        return 1 if i in hard else 2

    candidates = [i for i in range(7) if blocked(i) is None]
    limit = max(0, cap - len(existing))
    open_rest = set(rest_days)
    selected: tuple[int, ...] = ()
    for count in range(min(limit, len(candidates)), 0, -1):
        options = [combo for combo in combinations(candidates, count)
                   if len(open_rest - set(combo)) >= 1
                   and all(min(abs(a - b), 7 - abs(a - b)) > 1 for a, b in combinations(combo, 2))]
        if options:
            # Preferred days first, then non-run days, then spacing from hard
            # running, then earlier dates. Deterministic.
            selected = max(options, key=lambda combo: (
                sum(days[i]["weekday"] in preferred for i in combo),
                -sum(kind(i) for i in combo),
                min([abs(a - b) for a in combo for b in hard] or [7]),
                -sum(combo)))
            break

    def gap_ahead(i: int) -> int:
        ahead = [j - i for j in hard if j > i]
        return min(ahead) if ahead else 7 - i + 1

    # The heavier lower-body day goes furthest from the next hard run.
    ordered = sorted(selected, key=lambda i: (-gap_ahead(i), i))
    for slot, i in enumerate(ordered):
        template = ROTATION[(slot + len(existing)) % len(ROTATION)]
        day = date.fromisoformat(days[i]["date"])
        if light or (template == "lower" and race_date and 0 <= (race_date - day).days < 7):
            # No heavy leg day in the final week before a race.
            template = "light"
        session = strength_workout(template, equipment, light, phase=phase, week=week)
        placement = ("open", "after-hard-run", "after-easy-run")[kind(i)]
        session["placement"] = placement
        if placement == "after-easy-run":
            session["purpose"] = ("Run first, lift after: keep the run easy, then lift later the same day, a few hours apart if you can. "
                                  "No non-run day fit this week without crowding a long run or hard session. " + session["purpose"])
        elif placement == "after-hard-run":
            session["purpose"] = ("Hard day: do the run workout first and lift later the same day, ideally 3 or more hours apart. "
                                  "Stacking the hard work keeps your easy days easy. " + session["purpose"])
        days[i]["sessions"] = ([s for s in days[i]["sessions"] if s["sport"] != "rest"] + [session])
        info["days"].append({"date": days[i]["date"], "weekday": days[i]["weekday"], "title": session["title"],
                             "placement": placement, "durationMinutes": session["durationMinutes"]})
    info["days"].sort(key=lambda item: item["date"])
    info["scheduled"] = len(selected)
    info["logged"] = len(existing)
    info["notes"] = [
        "Lifting goes on a non-run day when one fits. If none does, it goes after a hard run (run first, lift later) and then after an easy run, so hard days stay hard and easy days stay easy.",
        "Never the day before a long run or hard session, never the day after one, never two lifting days in a row, and at least one full rest day stays free.",
        "The heavier lower-body session goes furthest from the next hard run. These are scheduling rules, not a personalized recovery guarantee.",
        "Effort-based: you choose the weight. Stop for pain. New to lifting? One set of each for the first two weeks.",
    ]
    for weekday in sorted(preferred, key=lambda d: [row["weekday"] for row in days].index(d)):
        i = [row["weekday"] for row in days].index(weekday)
        if i not in selected:
            reason = blocked(i) or "it would crowd another lifting day or the last rest day"
            info["notes"].append(f"{weekday} is a preferred lifting day, but it was skipped this week because {reason}.")
    if light:
        info["notes"].append("A light, race or post-race week gets at most one short, easy session.")
    elif phase in {"taper", "easier"}:
        info["notes"].append("An easier or taper week gets at most two sessions, with fewer sets and lighter weight.")
    if len(selected) + len(existing) < cap and rest_days:
        info["notes"].append(f"Only {len(selected)} new session(s) fit this week. Rest and run spacing take priority over filling every day.")
    if not rest_days:
        info["notes"].append("Your run or logged schedule has no full rest day. Consider making a day Rest; no strength was added.")
    return info
