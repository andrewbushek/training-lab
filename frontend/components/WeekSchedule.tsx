import type { PlanResponse, Session } from '@/lib/types';
import { miles, shortDate } from '@/lib/format';
import { sessionEffort } from '@/lib/effort';
import { degrees, degreesShort, HEAT_LABEL } from '@/lib/weather';

/** Rest between sets in plain words: 45 sec, 90 sec, 1 min, 2 min. */
export function restLabel(seconds?: number): string {
  if (!seconds) return '';
  return seconds >= 60 && seconds % 60 === 0 ? `${seconds / 60} min` : `${seconds} sec`;
}

/** A strength session laid out to follow in the gym: warm-up, then each lift with its dose, effort, rest and reason. */
function LiftDetails({ session }: { session: Session }) {
  const steps = session.warmupSteps?.length ? session.warmupSteps : session.warmup ? [session.warmup] : [];
  return <div className="lift-session">
    {session.effort&&<p className="lift-overall">{session.effort}</p>}
    {steps.length>0&&<><h4>Warm-up, about 5 to 8 minutes</h4><ol className="lift-warmup">{steps.map(step=><li key={step}>{step}</li>)}</ol></>}
    <h4>The lifts</h4>
    <ol className="lift-list">{session.exercises!.map(e=><li key={e.name} className="lift">
      <div className="lift-head"><strong>{e.name}</strong><span className="lift-dose num">{e.sets} × {e.reps}</span></div>
      {(e.effort||e.restSeconds)?<p className="lift-effort">{[e.effort, e.restSeconds?`Rest ${restLabel(e.restSeconds)} between sets.`:''].filter(Boolean).join(' ')}</p>:null}
      <p className="lift-cue">{e.cue}</p>
      {e.why&&<p className="lift-why"><span>Why for a runner:</span> {e.why}</p>}
    </li>)}</ol>
    <p className="quiet lift-safety">{session.safetyNote}</p>
  </div>;
}

/** The week, one day per row: what it is, how far, when to run it, and whether it is done. Tap a day for the details. */
export function WeekSchedule({ plan }: { plan: PlanResponse }) {
  return <section className="week-schedule" aria-label="Sessions this week">
    {plan.days.map(day=>{
      const forecastDay=plan.forecast?.days?.find(w=>w.date===day.date);
      const weather=day.weather;
      const active=day.sessions.filter(s=>s.sport!=='rest');
      const logged=active.some(s=>s.status==='done');
      const unrecorded=day.sessions.length>0&&day.sessions.every(s=>s.status==='unrecorded');
      const main=[...active].sort((a,b)=>(b.distanceMeters||0)-(a.distanceMeters||0))[0]||day.sessions[0];
      const runMeters=day.sessions.filter(s=>s.sport==='running').reduce((sum,s)=>sum+(s.distanceMeters||0),0);
      const lift=active.find(s=>s.sport==='strength');
      const liftMinutes=active.filter(s=>s.sport==='strength').reduce((sum,s)=>sum+(s.durationMinutes||0),0);
      const rideMinutes=active.filter(s=>s.sport==='cycling'&&s.status!=='done').reduce((sum,s)=>sum+(s.durationMinutes||0),0);
      // A run plus a lift reads as both, in order: run first, lift after.
      const both=Boolean(lift&&runMeters>0);
      const others=active.filter(s=>s!==main&&!(both&&s===lift));
      const title=unrecorded?'Nothing recorded':both?`${main.title} + ${lift!.title}`:day.sessions.length===1||!active.length?(main?.title||'Rest'):others.length===0?main.title:others.length===1?`${main.title} + ${others[0].title}`:`${main.title} + ${others.length} more`;
      const state=day.relation==='today'?(logged?'Done today':'Today'):logged?'Done':'';
      const short=(label:string)=>label.replace(' to ','–');
      const pace=!unrecorded&&main?(main.heatPaceLabel?`${short(main.heatPaceLabel)} in the heat`:main.paceLabel?short(main.paceLabel):''):'';
      const detail=[state,pace].filter(Boolean).join(' · ');
      const upcoming=day.relation!=='past'&&!logged;
      const outdoors=upcoming&&active.some(s=>s.sport==='running'||s.sport==='cycling');
      return <details className={`schedule-day${day.relation==='today'?' is-today':''}${logged?' is-done':''}${unrecorded?' is-empty':''}${lift?' has-lift':''}`} data-effort={unrecorded?'rest':main?sessionEffort(main):'rest'} key={day.date} open={day.relation==='today'}>
        <summary>
          <span className="schedule-date"><strong>{day.weekday.slice(0,3)}</strong><span>{shortDate(day.date)}</span></span>
          <span className="schedule-main">
            <strong>{title}</strong>
            {detail&&<span className="schedule-meta">{detail}</span>}
            {outdoors&&weather&&<span className="schedule-weather" data-heat={weather.level}>{weather.start?`Start ${weather.start} · ${degreesShort(weather.temperatureC)} → ${degreesShort(weather.highC)}C`:`${HEAT_LABEL[weather.level]||'Hot'} · up to ${degreesShort(weather.highC)}C`}</span>}
          </span>
          {both||(runMeters>0&&rideMinutes>0)
            ? <span className="schedule-figure is-dual"><span className="schedule-figure-line"><span className="num">{miles(runMeters)}</span><small>mi</small></span>{liftMinutes>0&&<span className="schedule-figure-line" data-effort="strength"><span className="num">{liftMinutes}</span><small>min</small></span>}{rideMinutes>0&&<span className="schedule-figure-line" data-effort="cross"><span className="num">{rideMinutes}</span><small>min</small></span>}</span>
            : <span className="schedule-figure">{runMeters>0?<><span className="num">{miles(runMeters)}</span><small>mi</small></>:(main?.sport==='strength'||main?.sport==='cycling')&&main.durationMinutes?<><span className="num">{main.durationMinutes}</span><small>min</small></>:null}</span>}
        </summary>
        <div className="schedule-details">{day.sessions.map((session,i)=><article key={i} data-effort={sessionEffort(session)} className={session.sport==='strength'?'is-lift':undefined}>
          {day.sessions.length>1&&<h3>{session.sport==='strength'&&both?`Then lift: ${session.title}`:session.title}</h3>}
          {session.purpose&&<><h4>Why this session</h4><p>{session.purpose}</p></>}
          {session.paceLabel&&<p className="schedule-pace">{session.heatPaceLabel?<>In this heat: <strong>{session.heatPaceLabel}</strong> <span className="quiet">(normally {session.paceLabel})</span></>:session.paceLabel}</p>}
          {(session.heatWorkoutSteps ?? session.workoutSteps)?.length ? <ol>{(session.heatWorkoutSteps ?? session.workoutSteps)!.map(step=><li key={step}>{step}</li>)}</ol> : null}
          {session.workoutRebalanceNote && <p className="quiet">{session.workoutRebalanceNote}</p>}
          {session.workoutNote && <p className="quiet">{session.workoutNote}</p>}
          {session.exercises?.length ? <LiftDetails session={session} /> : null}
        </article>)}
        {day.relation!=='past' && <section className="day-weather" aria-label="Training weather" data-heat={weather?.level}>
          <h3>Weather and when to run</h3>
          {weather ? <>
            <p className="day-weather-advice">{weather.advice}</p>
            <dl className="day-weather-facts">
              {weather.start&&<div><dt>At {weather.start}</dt><dd>{degrees(weather.temperatureC)}<small>feels {degrees(weather.feelsLikeC)}</small></dd></div>}
              <div><dt>Hottest, {weather.hottestHour}</dt><dd>{degrees(weather.highC)}<small>feels {degrees(weather.highFeelsLikeC)}</small></dd></div>
              {weather.rainPct!=null&&<div><dt>Rain chance</dt><dd>{Math.round(weather.rainPct)}%</dd></div>}
            </dl>
            {forecastDay&&forecastDay.suggestedWindows.length>1&&<details><summary>Other time options</summary>{forecastDay.suggestedWindows.slice(1).map(w=><p key={w.startLocal}>{w.startLocal.slice(11,16)}–{w.endLocal.slice(11,16)} · {w.rationale}</p>)}</details>}
            <p className="quiet">{weather.basis} {plan.forecast?.availabilityBasis}</p>
          </> : <p>{forecastDay?.message || plan.forecast?.message || 'Forecast unavailable for this date. No conditions assumed.'}</p>}
        </section>}
        </div>
      </details>;
    })}
  </section>;
}
