"use client";

import { RecoveryTrends } from "@/components/TrainingCharts";
import { TrainingNavigation } from "@/components/TrainingNavigation";
import { Shell } from "@/components/Shell";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { hours, liters, shortDate, weekdayShort } from "@/lib/format";

type Tone = "good" | "steady" | "watch";
type Readiness = { level: "good" | "steady" | "low"; title: string; note: string; detail: string } | null | undefined;
// Garmin sends no recovery score on this connection. The server reads each day
// from Body Battery peak, sleep score and HRV against its 7-day average.
function recoveryRead(readiness: Readiness): { title: string; tone: Tone } {
  if (!readiness) return { title: "Last night's sleep", tone: "steady" };
  return { title: readiness.title, tone: readiness.level === "low" ? "watch" : readiness.level };
}
function batteryTone(value?: number | null): Tone | undefined {
  if (value == null) return undefined;
  return value >= 76 ? "good" : value <= 50 ? "watch" : "steady";
}
function sentence(value?: string | null): string {
  return value ? value.charAt(0).toUpperCase() + value.slice(1).toLowerCase().replaceAll("_", " ") : "";
}
/** "7h 05m" with the unit letters set small beside the figures. */
function Duration({ seconds }: { seconds: number }) {
  const [h, m] = hours(seconds).split(" ");
  return <>{h.replace("h", "")}<small>h</small> {m.replace("m", "")}<small>m</small></>;
}
/** Server sentences carry ISO dates; show them the way the rest of the app does. */
function plainDates(text: string): string {
  return text.replace(/\d{4}-\d{2}-\d{2}/g, date => shortDate(date));
}
function usual(value?: number | null): string | null {
  return value == null ? null : `Usual ${value}`;
}

export default function RecoveryPage() {
  const { data, source } = useLab("/recovery?days=90", catalog.recovery);
  // The newest row can be an empty placeholder for today, so lead with the latest night that was actually recorded.
  const newest = data.nights[data.nights.length - 1];
  const last = [...data.nights].reverse().find(night => night.overallScore != null || night.totalSleepSeconds != null || night.bodyBatteryPeak != null || night.hrv != null) ?? newest;
  const isNewest = last === newest;
  const total = (last?.deepSleepSeconds || 0) + (last?.remSleepSeconds || 0) + (last?.lightSleepSeconds || 0) + (last?.awakeSeconds || 0);
  const share = (value?: number | null) => (total && value ? `${(value / total) * 100}%` : "0%");
  const read = recoveryRead(last?.readiness);
  const base = data.baselines;
  const stages = last ? [
    { id: "deep", label: "Deep", seconds: last.deepSleepSeconds },
    { id: "rem", label: "REM", seconds: last.remSleepSeconds },
    { id: "light", label: "Light", seconds: last.lightSleepSeconds },
    { id: "awake", label: "Awake", seconds: last.awakeSeconds },
  ] : [];
  return (
    <Shell meta={data.meta} source={source}>
      <TrainingNavigation />
      {source === "loading" ? <p className="empty">Loading recovery…</p> : <div className="insight">
        <header className="insight-top"><h1>Recovery</h1></header>

        {last ? (
          <article className="hero" data-tone={read.tone}>
            <p className="hero-label"><i className="effort-dot" aria-hidden="true" />{isNewest ? "Last night" : "Latest night on file"} · {weekdayShort(last.date)} {shortDate(last.date)}</p>
            <h2>{read.title}</h2>
            <div className="night-figures">
              <p className="night-figure"><span className="num">{last.overallScore ?? "–"}</span><span className="night-unit">Sleep score</span></p>
              <p className="night-figure"><span className="num">{last.totalSleepSeconds == null ? "–" : <Duration seconds={last.totalSleepSeconds} />}</span><span className="night-unit">Asleep</span></p>
            </div>
            {total ? <>
              <div className="stages" role="img" aria-label={`Sleep stages: ${stages.map(stage => `${stage.label.toLowerCase()} ${stage.seconds == null ? "not recorded" : hours(stage.seconds)}`).join(", ")}.`}>
                {stages.map(stage => <i key={stage.id} className={stage.id} style={{ width: share(stage.seconds) }} />)}
              </div>
              <ul className="stage-list">
                {stages.map(stage => <li key={stage.id}><i className={`stage-mark ${stage.id}`} aria-hidden="true" /><span className="stage-name">{stage.label}</span><span className="stage-time">{stage.seconds == null ? "–" : hours(stage.seconds)}</span></li>)}
              </ul>
            </> : null}
            {last.readiness?.detail || base.sleepScore != null ? <p className="hero-purpose">{last.readiness?.detail}{last.readiness?.detail && base.sleepScore != null ? " " : ""}{base.sleepScore != null ? `Your usual sleep score is ${base.sleepScore}.` : ""}</p> : null}
          </article>
        ) : (
          <article className="hero" data-tone="steady">
            <h2>No night on file</h2>
            <p className="hero-purpose">Wear your watch overnight and sync Garmin. Last night's sleep shows here.</p>
          </article>
        )}

        <section className="tiles" aria-label={isNewest ? "Last night in numbers" : "Latest night in numbers"}>
          <div className="tile">
            <span className="tile-label">HRV</span>
            <strong className="num">{last?.hrv ?? "–"}<small> ms</small></strong>
            <span className="tile-note">{sentence(last?.hrvStatus) || "Overnight average"}</span>
            {last?.hrvWeeklyAvg != null || base.hrv != null ? <span className="tile-sub">{last?.hrvWeeklyAvg != null ? `7-day average ${last.hrvWeeklyAvg}` : `Usual ${base.hrv}`}{last?.hrvWeeklyAvg != null && base.hrv != null ? `, usual ${base.hrv}` : ""}</span> : null}
          </div>
          <div className="tile">
            <span className="tile-label">Resting heart rate</span>
            <strong className="num">{last?.restingHeartRate ?? "–"}<small> bpm</small></strong>
            {usual(base.restingHeartRate) ? <span className="tile-note">{usual(base.restingHeartRate)}</span> : null}
          </div>
          <div className="tile">
            <span className="tile-label">Body Battery</span>
            <strong className="num">{last?.bodyBatteryPeak ?? "–"}</strong>
            <span className="tile-note" data-tone={batteryTone(last?.bodyBatteryPeak)}>Highest of the day</span>
            {last?.bodyBatteryCharged != null && last?.bodyBatteryDrained != null ? <span className="tile-sub">Charged {last.bodyBatteryCharged}, drained {last.bodyBatteryDrained}</span>
              : usual(base.bodyBatteryPeak) ? <span className="tile-sub">{usual(base.bodyBatteryPeak)}</span> : null}
          </div>
          {/* Garmin reads blood oxygen on some nights only, so the tile shows on the nights it has a reading. */}
          {last?.spo2Avg != null ? <div className="tile">
            <span className="tile-label">Blood oxygen</span>
            <strong className="num">{last.spo2Avg}<small> %</small></strong>
            {last.spo2Low != null ? <span className="tile-note">Lowest {last.spo2Low}</span> : null}
            {usual(base.spo2Avg) ? <span className="tile-sub">{usual(base.spo2Avg)}</span> : null}
          </div> : null}
          {last?.hydrationMl != null ? <div className="tile">
            <span className="tile-label">Water</span>
            <strong className="num">{liters(last.hydrationMl)}<small> L</small></strong>
            {last.hydrationGoalMl != null ? <span className="tile-note">Goal {liters(last.hydrationGoalMl)} L</span> : null}
          </div> : null}
        </section>

        <section aria-label="Recovery trends">
          <div className="section-head"><h2>The bigger picture</h2></div>
          {data.story ? <p className="insight-note">{plainDates(data.story)}</p> : null}
          <RecoveryTrends nights={data.nights} asOf={data.meta.asOf} />
        </section>

        {data.flags.length ? (
          <section aria-label="Things to watch">
            <div className="section-head"><h2>Worth a look</h2></div>
            {data.flags.map((flag) => (
              <div className="flag" key={flag.id}>
                <strong>{flag.title}</strong>
                <p>{shortDate(flag.date)}. {plainDates(flag.detail)}</p>
              </div>
            ))}
          </section>
        ) : null}
      </div>}
    </Shell>
  );
}
