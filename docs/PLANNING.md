# Weekly run and strength proposals

The authenticated `/api/plan` preferences include `runDayMiles`, `fullRestDays`, `strengthSessions` (0–3), `strengthEquipment` (`bodyweight`, `dumbbells` or `gym`), `strengthDays` (preferred lifting weekdays, empty for automatic) and `runWorkouts` (`balanced` or `easy`). Strength stays off by default, for new and existing profiles, so saved preferences never change on their own. Older saved preferences (strength off, or 1–2 sessions with bodyweight or dumbbells) validate and behave as before. No new endpoint, credential, provider, or outbound data flow is added. Coach context receives only validated numbers and enums; the free-text planning note is never sent.

Choose Run, Open or Rest for each day. Run distances are in miles; a blank distance allows automatic allocation. If every selected run day has a distance and the weekly goal is blank, those distances define the weekly target. Otherwise the blank weekly goal uses recent volume or the sum of entered distances, whichever is greater. An explicit total cannot be lower than the entered distances. Per-day requests are capped at 20 miles and the total at 80 miles. These are product bounds, not personalized training recommendations.

Logged sessions and past dates stay unchanged. Entered distances pin unlogged run days rather than being silently topped up. If a recovery adjustment or logged distance leaves less room in the weekly target, the remaining requested distances are reduced proportionally and the plan explains that saved requests are unchanged. Unscheduled mileage is shown instead of forcing it into a pinned day.

## Recovery and the plan (`backend/app/domain/readiness.py`)

Garmin's sleep feed on this connection has an overall sleep score but no recovery, duration or quality score, so the plan never reads one. Each day gets a recovery read from three numbers Garmin does send:

- **Body Battery peak** (the day's `bodyBatteryHigh`, falling back to the latest or end-of-day value). Garmin's bands are 76–100 high, 51–75 medium, 26–50 low. 76 or more is good; 50 or less is low.
- **Sleep score.** Garmin's bands are 90+ excellent, 80–89 good, 60–79 fair, under 60 poor. 80 or more is good; under 60 is low.
- **HRV against its own 7-day average.** Night-to-night HRV normally moves a few percent. Within 3% of the average (or above it) is good; more than 10% below is low.

A day reads **low** only when at least two of the three are low, so one noisy number never marks a day. It reads **good** when nothing is low and at least two are good (or the only one on file is good). Otherwise it reads steady.

The week eases off when **at least 3 of the last 7 days read low and at least 4 of those days have a read**. Then the target drops by 30%, the week becomes a recovery week (easy runs only, long run capped at 16 km) and lifting pauses. Missing days never count as low. With no recovery data at all the plan uses training load only (form below −30 or load ratio above 1.5 still reduce the week). The same daily read drives the Recovery screen's headline and a "Recovery has read low" flag (two low days within a week). These are training rules, not a medical assessment. `test_readiness.py` covers the thresholds, the edges, the weekly rule and the plan text.

Threshold pace comes from the saved marathon goal (2.5% faster than goal pace). Workout reps never arrive from this connection, and per-kilometre splits worked out from samples are not treated as reps.

## The lifting regimen (`backend/app/domain/strength.py`)

Built for a marathoner, not as a general circuit. Two sessions a week is the recommended setting:

- **Lower-body strength**: a squat (barbell back squat, goblet squat, or slow bodyweight squat), a hip hinge (Romanian deadlift, or single-leg RDL without weights), a straight-knee calf raise, a bent-knee (soleus) calf raise, and a dead bug.
- **Single-leg, upper body and core**: rear-foot-elevated split squat, an upper-body push (bench press, floor press or push-up), an upper-body pull (cable row or pulldown, one-arm row, or prone Y/W raise), side-hip work (cable hip abduction or side-lying leg raise) and anti-rotation core (Pallof press or side plank).
- **Optional third session** (choose 3): a light 15–25 minute session of glute bridges, calf raises, bird dogs, side planks and easy push-ups.

Each session has a warm-up as steps, and each exercise has sets × reps, an effort cue in plain words ("leave 2 good reps in the tank"), rest between sets, a form cue and one line on why it helps a runner. Full sessions are 30–45 minutes. The app never prescribes kilograms or pounds: the athlete picks a weight that matches the effort cue. The safety note says this is effort guidance, not a prescription or medical assessment; stop for pain; new lifters do one set of each for the first two weeks.

## Progression and training phase

Four-week blocks. With a primary race ahead they count back from race day, so the heaviest week (week 3) is the last one before the taper and the easier weeks fall four, eight and twelve weeks before that. With no race ahead they follow the calendar (counted from Monday 1 January 2024). Either way a week's place in the block is the same on every rebuild:

1. Week 1: settle in. Two working sets of the main lifts, leave 3 good reps in the tank.
2. Week 2: one more set (3 sets), leave 2–3 reps.
3. Week 3: same sets, a little more weight if week 2 looked clean, leave 2 reps.
4. Week 4: easier. Back to 2 sets, about week-1 weight, leave 4 reps; at most two sessions.

The training phase overrides the block, most conservative first. Race week (primary race within the displayed week) and the week after a race: one light session, one set each. A recovery or sharpening week: one light session. Taper (race 7–20 days after the week's Monday): at most two sessions, two sets, lighter. Any day within 7 days of the race gets the light session instead of the lower-body day. No lifting in the final three days before a race, on race day, or in the three days after it. Recovery or load flags that reduce the week still pause lifting entirely.

## When to lift and when to run

Keep hard days hard and easy days easy. A lifting session is never placed:

- on a full-rest day, a past or logged day, or the long-run day (any run titled long, or any run of 13 miles or more that is not a quality session);
- the day before a long run or hard session (including Sunday before a pinned 13+ mile Monday);
- the day after a long run or hard session (including Monday after a long, hard or strength Sunday last week);
- next to another lifting day, logged or planned (wrapping Sunday to Monday);
- if it would leave the displayed week without a full rest day.

Among the days left, the planner prefers the athlete's preferred lifting days, then an Open (non-run) day, then later the same day as a hard run (run first, lift at least a few hours later), then later the same day as an easy run. The session text says "Run first, lift after" or "Hard day" when it shares a day. The heavier lower-body session goes on the chosen day furthest from the next hard run. A preferred day that breaks a rule is skipped and the plan says why. Logged strength counts towards the request. Run days, rest days and pinned distances never change because of lifting. These rules cannot assess individual recovery, injury restrictions, or unknown next-week training.

## What the athlete sees

- **Plan, near the top:** when saved lifting is off, an "Add strength training to your week" card with three one-tap choices (At a gym, Dumbbells at home, No equipment) that save two sessions a week. With unsaved schedule edits open, the tap only joins the draft. When lifting is on, a "Lifting this week" list shows each lifting day, its session and whether it is after a run, plus the block-week or phase line.
- **Week strip (Plan and Today):** a short bar in the strength color under every lifting day; a lift-only day reads "Lift".
- **Day rows:** a run plus a lift reads as both: "Threshold reps + Lower-body strength", with miles and minutes. Opening the day shows the run, then "Then lift", warm-up steps, and each lift with dose, effort, rest, form cue and why.
- **Change my regular schedule:** lifting sessions (Off, 1, 2 recommended, 3 with a light third), equipment (No equipment, Dumbbells at home, Full gym) and optional preferred lifting days. Changes save only with Save & rebuild week; failed saves keep the draft and Discard edits restores saved preferences. Repeated submissions are guarded.
- **Coach:** the system prompt lists the same keys and ranges and tells Coach to place lifting around runs and explain each lifting day. Proposals are validated by `PlanPreferences` and are never saved until accepted.

`TrainingFuelIdeas` provides collapsed, user-selected examples for everyday, easy-run, long-run, strength and rest days. It makes no calorie, weight-loss, medical or personalized nutrition prescription, does not log consumed food, and has no storage or network side effects.

## Verification

- Backend: `PYTHONPATH=. python -m pytest -q` using `backend/requirements.txt`.
- Coach: `npm test` in `coach/`.
- Frontend: `npm test`, `npx tsc --noEmit`, then `npm run build`.
- `test_strength_planning.py` covers fixed/automatic mileage, recovery reductions, history, all 128 run-day combinations (including the lift-after-easy-run fallback), rest, exercise variants, weekly boundaries, persistence, validation and external-context exclusion.
- `test_strength_regimen.py` covers the placement rules across schedules, session counts and week types; the six-day runner; hard-day versus easy-day fallback; pinned distances; preferred days; calendar block weeks and progression; the light third session; race week, taper and post-race; the gym option end to end; and backward compatibility.
- `strength-planning.test.cjs` covers old preferences, the gym and preferred-day roundtrip, validation, the one-tap offer (saves only the strength change, joins unsaved edits, failure changes nothing), the run-plus-lift row, the week-strip marker, and that no list item holding text gets grid or flex.
- Review `/plan` at phone width in light and dark, an opened lifting day, and the week strip on Today. Use synthetic data and do not mutate live preferences for QA.

## Season plan, run reads and one-week asks (2026-11-24)

- **Season plan.** `POST /api/season` has Coach write one row per week from now to the primary race (`backend/app/domain/season.py`, Coach route `/season`). The app checks the weeks against the calendar and applies step-up limits before saving to `settings/season`: a week at most 10% or 3 miles above the biggest so far, a long run at most 2 miles past the longest so far (cap 22), a taper in the last two weeks, race week at most 30 miles. Trims are saved as plain notes. A season stops counting when the race date, distance or goal changes.
- **Weeks draw from the season.** With a current season, `build_plan` takes the week's total (`season_miles`) and long run from it, never below pinned distances, and the week's hard day or long run shows the season's key session. Recovery and sharpening weeks still scale it. Race day is a session on the plan; days after it are rest.
- **One-week asks.** With a season, a weekly total someone asks for is filed under that week in `weekMiles` (server-written) and never becomes a standing total. Without a season the saved total carries forward as before.
- **Run reads.** `POST /api/runs/read` has Coach say what each unread recent run was from its pace and heart-rate trace (`backend/app/domain/verdict.py`, Coach route `/runs`); same-day runs are sent together. The verdict is saved on the run, survives every sync, and is believed over Garmin's label. `PUT /api/activities/{id}/effort` is the athlete's own call and wins.
- **What leaves the app.** Numbers, dates, pace strings and fixed vocabulary only. No run names, race names, notes or locations.
- Tests: `test_season.py`, `test_verdict.py`, and the season and run-reader cases in `coach/test/coach.test.mjs`.

## Race courses (2026-12-31)

- **Where a course comes from.** Either the course file (GPX) the athlete adds to a race in Settings, or `backend/app/domain/courses.json` for a race whose organizer publishes one. The athlete's own file wins. The browser reads the file and keeps up to 400 evenly spaced heights and the distance they cover (`frontend/lib/course-file.ts`). Positions, names and times in the file are never sent or saved.
- **What is read.** `backend/app/domain/course.py` works out total climb and descent, the high point, each real climb with its mile, length and grade, and whether the course is flat, rolling or hilly. Rises under 2 m are treated as map noise, which is also why a total can differ from the organizer's: every site leaves out small bumps in its own way, and the card says so. A climb is at least 6 m up, rises faster than ground called flat (0.4%), and is over once the road has given back 4 m, so a hill with small dips in it stays one climb. A course is rolling from 4 m of climbing per km and hilly from 8. These limits are this app's own.
- **Compared with training.** The course sits beside what the athlete's own runs climbed per km over the last eight weeks. With under five runs or 30 km there is no comparison.
- **Coach.** Chat and the season plan get the reading in feet and miles, never the heights, the race's name or its place. Both are told to train for that ground and to say nothing about the course that they were not given. The season record keeps the course it was written for, and Plan suggests a rewrite when the course is new or has changed.
- **When it stops counting.** A course file is ignored once the race's distance is more than 6% (or 0.5 km) away from it, and Settings asks for a new one. A triathlon has a course per leg.
- **Add a course to `courses.json`.** Use the organizer's own file, and give `named` (words the race's name must contain), `notNamed` (words that mean another race), `distanceKm`, `source` with `label`, `url` and the `year` of the course, and `heightsM`. Races carry no location, so the name and distance decide. When the year is earlier than the race, the card says the course may change.
- Tests: `test_course.py`, `frontend/scripts/course.test.cjs` and the course case in `coach/test/coach.test.mjs`.

## Bike rides (2026-12-20)

- `rideDays` (weekday to minutes, every week) and `datedRides` (ISO date to minutes, one-off) hold easy rides of 15 to 300 minutes. A ride never sits on a saved full-rest day; a dated ride on one takes that day out of rest for its week.
- Rides are placed last (`fill_rides` in `plan.py`), so runs, pinned distances, mileage and lifting are unchanged. A ride on a run day reads "Ride after the run"; on a non-run day it replaces the rest entry. Under 90 minutes is an "Easy spin", 90 or more an "Easy endurance ride". No ride on race day or a day with a logged ride.
- Saving from the schedule editor keeps saved rides. Coach proposes rides with these keys and uses forecast wind to pick calmer days.
- If Coach's reply says it changed the week but carries no usable preferences (none, or rejected by the planner), the API asks Coach once more with the reason, so the athlete gets a plan to accept. Tests: `test_rides.py`.
