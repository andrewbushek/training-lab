"use client";

import { FitnessCharts } from "@/components/Charts";
import { GoalScale } from "@/components/GoalScale";
import { Shell } from "@/components/Shell";
import { useLab } from "@/lib/api";
import type { Vo2Info } from "@/lib/types";
import { catalog } from "@/lib/catalog";
import { clock, shortDate } from "@/lib/format";

function raceTime(label?: string | null): string {
  return label ? label.replace(/^0:/, "") : "–";
}

export default function FitnessPage() {
  const { data, source } = useLab("/fitness", catalog.fitness);
  const goals = data.goals;
  const pr = data.prComparison;
  const dynamics = data.dynamics;
  const vo2 = data.vo2.length ? [...data.vo2].sort((a, b) => a.date.localeCompare(b.date))[data.vo2.length - 1] : null;
  const age = data.chronologicalAge ?? goals.age;
  const gapSize = goals.gapToGoalSeconds == null ? null : clock(Math.abs(goals.gapToGoalSeconds)).replace(/^0:/, "");
  const info = data as typeof data & Vo2Info;
  const estimated = info.predictionSource === "estimate";
  const vo2Estimated = info.vo2Source === "estimate";
  const watch = info.watchVo2max ?? null;
  const goalRead = !goals.predictedSeconds ? "A race estimate appears once there are a few steady runs with heart rate to work from."
    : !goals.goalSeconds || goals.gapToGoalSeconds == null ? "No marathon goal saved yet."
    : goals.gapToGoalSeconds < 0 ? `${gapSize} inside your ${goals.goalLabel} goal`
    : goals.gapToGoalSeconds > 0 ? `${gapSize} to find for your ${goals.goalLabel} goal`
    : `Level with your ${goals.goalLabel} goal`;
  return (
    <Shell meta={data.meta} source={source}>
      <div className="insight">
        <header className="insight-top"><h1>Fitness</h1>{goals.goalSeconds ? <p>Goal {goals.goalLabel}</p> : null}</header>

        <article className="hero" data-tone={goals.gapToGoalSeconds != null && goals.gapToGoalSeconds > 0 ? "steady" : "good"}>
          <p className="hero-label"><i className="effort-dot" aria-hidden="true" />{estimated ? "Marathon estimate" : "Marathon prediction"}{goals.predictedAsOf ? ` · ${shortDate(goals.predictedAsOf)}` : ""}</p>
          <p className="hero-figure race-figure"><span className="num">{goals.predictedLabel || "–"}</span></p>
          <p className="hero-pace">{goalRead}</p>
          <dl className="race-set" aria-label="Other race predictions">
            <div><dt>Half</dt><dd className="num">{raceTime(goals.halfLabel)}</dd></div>
            <div><dt>10K</dt><dd className="num">{raceTime(goals.tenKLabel)}</dd></div>
            <div><dt>5K</dt><dd className="num">{raceTime(goals.fiveKLabel)}</dd></div>
          </dl>
          <p className="hero-purpose">{estimated
            ? "The app’s estimate from its own VO2 max reading of your recent runs. It shows what current fitness could support with the training to go the distance, not a promise for race day."
            : "Garmin's estimate from your recent running. A guide to current fitness, not a promise for race day."}</p>
        </article>

        <section className="tiles" aria-label="Fitness now">
          <div className="tile">
            <span className="tile-label">VO2 max</span>
            <strong className="num">{vo2 ? vo2.value.toFixed(1) : "–"}</strong>
            <span className="tile-note">{vo2 ? (vo2Estimated ? `App estimate, ${shortDate(vo2.date)}` : `As of ${shortDate(vo2.date)}`) : "Needs a few steady runs"}</span>
            <span className="tile-sub">{vo2 && watch != null ? `Your watch says ${watch}` : "mL/kg/min"}</span>
          </div>
          <div className="tile">
            <span className="tile-label">Fitness age</span>
            <strong className="num">{data.fitnessAge ?? "–"}</strong>
            <span className="tile-note">{age != null ? `Actual age ${age}` : "Actual age not saved"}</span>
          </div>
          <div className="tile">
            <span className="tile-label">Goal pace</span>
            <strong className="num">{goals.goalSeconds ? goals.goalPaceMi : "–"}<small> /mi</small></strong>
            <span className="tile-note">{goals.goalSeconds ? `For a ${goals.goalLabel} marathon` : "No marathon goal saved"}</span>
          </div>
          <div className="tile">
            <span className="tile-label">Marathon best</span>
            <strong className="num">{goals.prSeconds ? goals.prLabel : "–"}</strong>
            <span className="tile-note">{goals.prSeconds ? `${goals.prRaceName} ${goals.prDate}`.trim() : "No marathon PR saved"}</span>
          </div>
        </section>

        <GoalScale goals={goals} />

        <section aria-label="Fitness over time">
          <div className="section-head"><h2>Over time</h2></div>
          <FitnessCharts
            predictions={data.predictions}
            vo2={data.vo2}
            ctl={data.ctlSeries}
            goal={goals.goalSeconds}
            cutoff={goals.cutoffSeconds}
            pr={goals.prSeconds}
          />
        </section>

        <section aria-label="This build next to your best one">
          <div className="section-head"><h2>This build next to your PR build</h2></div>
          <div className="tiles">
            <div className="tile"><span className="tile-label">Typical week now</span><strong className="num">{pr.typicalWeeklyMiles ?? "–"}<small> mi</small></strong><span className="tile-note">Recent normal weeks</span></div>
            <div className="tile"><span className="tile-label">Last 4 weeks</span><strong className="num">{pr.recentAvgMiles ?? "–"}<small> mi</small></strong><span className="tile-note">Average, cutbacks included</span></div>
            <div className="tile"><span className="tile-label">PR build average</span><strong className="num">{pr.avgWeeklyMiles ?? "–"}<small> mi</small></strong><span className="tile-note">Miles a week</span></div>
            <div className="tile"><span className="tile-label">PR build biggest week</span><strong className="num">{pr.peakWeeklyMiles ?? "–"}<small> mi</small></strong><span className="tile-note">Most miles in one week</span></div>
            <div className="tile"><span className="tile-label">Fitness now</span><strong className="num">{pr.currentCtl ? Math.round(pr.currentCtl) : "–"}</strong><span className="tile-note">Training load (CTL)</span></div>
            <div className="tile"><span className="tile-label">PR build peak fitness</span><strong className="num">{pr.peakCtl ?? "–"}</strong><span className="tile-note">Training load (CTL)</span></div>
          </div>
          <details className="chart-more">
            <summary>About this comparison</summary>
            <p>
              {pr.reconstructed
                ? `The ${pr.raceName} block from ${pr.start} to ${pr.end} is a sample reconstruction for comparison, not a live import.`
                : `Miles in the PR window are from cached runs.`}
              {" "}Goal marathon time is {clock(goals.goalSeconds)}.
            </p>
          </details>
        </section>

        {dynamics ? (
          <section aria-label="Running form">
            <div className="section-head"><h2>Running form</h2></div>
            <p className="insight-note">From {dynamics.name}, {shortDate(dynamics.date)}.</p>
            <div className="tiles">
              <div className="tile"><span className="tile-label">Cadence</span><strong className="num">{dynamics.cadence ? Math.round(dynamics.cadence) : "–"}</strong><span className="tile-note">Steps a minute</span></div>
              <div className="tile"><span className="tile-label">Ground contact</span><strong className="num">{dynamics.groundContactMs ? Math.round(dynamics.groundContactMs) : "–"}<small> ms</small></strong><span className="tile-note">Time on the ground each step</span></div>
              <div className="tile"><span className="tile-label">Stride</span><strong className="num">{dynamics.strideLengthM?.toFixed(2) ?? "–"}<small> m</small></strong><span className="tile-note">Length of each stride</span></div>
              <div className="tile"><span className="tile-label">Bounce</span><strong className="num">{dynamics.verticalOscCm?.toFixed(1) ?? "–"}<small> cm</small></strong><span className="tile-note">Up and down each step</span></div>
            </div>
          </section>
        ) : null}
      </div>
    </Shell>
  );
}
