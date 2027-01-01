import Link from "next/link";
import type { Goals } from "@/lib/types";
import { clock, gap, shortDate } from "@/lib/format";

function stripHours(value: string): string {
  return value.replace(/^0:/, "");
}

/** How far the prediction sits from one target, using the gap the API already worked out. */
function gapRead(seconds: number | null | undefined): { text: string; tone?: "good" | "watch" } | null {
  if (seconds == null) return null;
  if (seconds === 0) return { text: "Level" };
  const size = stripHours(clock(Math.abs(seconds)));
  return seconds < 0 ? { text: `${size} in hand`, tone: "good" } : { text: `${size} to find`, tone: "watch" };
}

export function GoalScale({ goals }: { goals: Goals }) {
  if (!goals.markers.length) {
    return <section className="goal-scale" aria-label="Marathon targets">
      <div className="section-head"><h2>Against your targets</h2></div>
      <p className="quiet">No saved race targets or predictions yet. <Link href="/settings">Add your goal in Settings</Link> and it will show here.</p>
    </section>;
  }
  const seconds = goals.markers.map((marker) => marker.seconds);
  const min = Math.min(...seconds) - 80;
  const max = Math.max(...seconds) + 80;
  const span = max - min || 1;
  const at = (value: number) => `${((value - min) / span) * 100}%`;
  const predicted = goals.markers.find((marker) => marker.key === "predicted");
  const gaps: Record<string, number | null> = { goal: goals.gapToGoalSeconds, cutoff: goals.gapToCutoffSeconds, bq: goals.gapToBqSeconds, pr: goals.gapToPrSeconds };
  const rows = [...(predicted ? [predicted] : []), ...goals.markers.filter((marker) => marker.key !== "predicted")];
  return (
    <section className="goal-scale" aria-label="Marathon targets">
      <div className="section-head"><h2>Against your targets</h2></div>
      <ol className="goal-rows">
        {rows.map((marker) => {
          const isPredicted = marker.key === "predicted";
          const read = isPredicted ? null : gapRead(gaps[marker.key]);
          const from = predicted ? Math.min(predicted.seconds, marker.seconds) : marker.seconds;
          const to = predicted ? Math.max(predicted.seconds, marker.seconds) : marker.seconds;
          return (
            <li key={marker.key} className={isPredicted ? "goal-row is-predicted" : "goal-row"}>
              <div className="goal-row-head">
                <span className="goal-name">{isPredicted ? "Predicted today" : marker.label}</span>
                {read ? <span className="goal-gap" data-tone={read.tone}>{read.text}</span> : null}
              </div>
              <div className="goal-row-body">
                <strong className="num">{clock(marker.seconds)}</strong>
                <div className="goal-track" aria-hidden="true">
                  {!isPredicted && predicted ? <i className="goal-span" data-tone={read?.tone} style={{ left: at(from), width: `${((to - from) / span) * 100}%` }} /> : null}
                  {predicted ? <i className="goal-pred" style={{ left: at(predicted.seconds) }} /> : null}
                  {!isPredicted ? <i className="goal-dot" style={{ left: at(marker.seconds) }} /> : null}
                </div>
              </div>
            </li>
          );
        })}
      </ol>
      <div className="goal-axis" aria-hidden="true"><span>Faster</span><span>Slower</span></div>
      <details className="chart-more">
        <summary>About these targets</summary>
        <p>
          Predicted {goals.predictedLabel || "not on file"} as of {goals.predictedAsOf ? shortDate(goals.predictedAsOf) : "the latest read"}.{" "}
          {gap(goals.gapToGoalSeconds, "the saved goal")}. {gap(goals.gapToCutoffSeconds, `the ${goals.cutoffLabel} cutoff target`)}.{" "}
          {gap(goals.gapToBqSeconds, `the ${goals.bqAgeGroup} standard`)}.
        </p>
        <p>
          {goals.bqSeconds ? <>Configured qualifying target: {goals.bqLabel}{goals.bqAgeGroup ? ` (${goals.bqAgeGroup})` : ""}. </> : "No qualifying target saved. "}
          {goals.cutoffSeconds ? <>Buffered target: {goals.cutoffLabel}. </> : null}
          {goals.goalSeconds ? <>Goal pace is {goals.goalPaceMi} /mi. </> : "No marathon goal saved. "}
          {goals.triathlonGoal || ""}
        </p>
      </details>
    </section>
  );
}
