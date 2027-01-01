import Link from "next/link";
import { TrainingLine } from "./TrainingLine";
import { type Effort } from "@/lib/effort";
import type { WeekGlance } from "@/lib/types";

const KEY: [Effort, string][] = [
  ["easy", "Easy"],
  ["long", "Long"],
  ["hard", "Hard"],
  ["strength", "Strength"],
];

function mileLabel(miles: number): string {
  return miles.toFixed(1).replace(/\.0$/, "");
}

/** Weekly progress, with one interactive distance chart shared with Coach. */
export function WeekLanes({
  week,
  href = "/plan",
  title = "Saved week",
}: {
  week: WeekGlance;
  href?: string | null;
  title?: string;
}) {
  const logged = week.loggedMiles ?? 0,
    target = week.targetMiles ?? 0;
  const share = target > 0 ? Math.min(100, (logged / target) * 100) : 0;
  return (
    <section className="week-glance" aria-label={title}>
      <div className="week-head">
        <h2>{title}</h2>
        {href ? (
          <Link
            href={href}
            aria-label={
              mileLabel(logged) +
              " of " +
              mileLabel(target) +
              " mi logged. See week"
            }
          >
            {mileLabel(logged)} of {mileLabel(target)} mi{" "}
            <span aria-hidden="true">›</span>
          </Link>
        ) : null}
      </div>
      {!href && (
        <>
          <p className="week-total">
            <strong className="num">{mileLabel(logged)}</strong>
            <span>of {mileLabel(target)} miles run</span>
          </p>
          <div
            className="week-progress"
            role="progressbar"
            aria-label="Weekly mileage"
            aria-valuemin={0}
            aria-valuemax={Math.max(1, target, logged)}
            aria-valuenow={logged}
            aria-valuetext={
              mileLabel(logged) + " of " + mileLabel(target) + " miles run"
            }
          >
            <i style={{ width: `${share}%` }} />
          </div>
        </>
      )}
      <TrainingLine days={week.days} />
      <ul className="effort-key" aria-label="What the colors mean">
        {KEY.map(([effort, label]) => (
          <li key={effort} data-effort={effort}>
            <i aria-hidden="true" />
            {label}
          </li>
        ))}
      </ul>
    </section>
  );
}
