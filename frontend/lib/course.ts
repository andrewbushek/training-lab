// Puts a race's course into words and marks. Heights arrive in meters and distances in km;
// the app speaks feet and miles, as it does for runs.
import type { CourseView, RaceClimb } from "@/lib/types";

const MILE_KM = 1.609344;
const FEET = 3.28084;
/** Small hills stay small: a flat course never fills the chart. */
const LEAST_SPAN_M = 40;

export const inMiles = (km: number) => km / MILE_KM;
const miles = (km: number) => inMiles(km).toFixed(1);
export const inFeet = (m: number) => Math.round(m * FEET).toLocaleString("en-US");
const perMile = (metersPerKm: number) => Math.round(metersPerKm * FEET * MILE_KM);

export function courseKind(course: CourseView): string {
  if (course.kind === "flat") return course.climbs.length ? "Mostly flat" : "Flat";
  return course.kind === "hilly" ? "Hilly" : "Rolling";
}

export function climbWords(climb: RaceClimb): { where: string; what: string } {
  return { where: `Mile ${miles(climb.fromKm)}`, what: `${inFeet(climb.climbM)} ft up over ${miles(climb.km)} mi` };
}

/** What the ground asks of the runner, then how it compares with where they train. */
export function courseRead(course: CourseView, distanceKm: number, usualPerKm?: number | null): string[] {
  const long = distanceKm > 20;
  const rhythm = `holding one rhythm ${long ? "for hours" : "all the way"}, so practice ${long ? "long stretches" : "stretches"} at race pace on flat ground`;
  // Of climbs about as big as each other, the last is the one to train for.
  const most = Math.max(...course.climbs.map((climb) => climb.climbM));
  const biggest = course.climbs.filter((climb) => climb.climbM >= most * 0.9).at(-1);
  const late = biggest && biggest.fromKm > distanceKm * (2 / 3);
  const lines = [
    course.kind === "hilly" ? "Put hills into your easy and long runs, and pace this one by effort instead of the watch."
      : course.kind === "rolling" ? "Run the climbs by effort and let the pace come back on the way down."
        : biggest ? `The work is ${rhythm}. ${late ? `The climb to prepare for comes late, at mile ${miles(biggest.fromKm)}: finish a few long runs on a hill like it.` : `The biggest climb is at mile ${miles(biggest.fromKm)}.`}`
          : `The work is ${rhythm}.`,
  ];
  if (usualPerKm != null) {
    const here = course.climbM / distanceKm;
    const far = Math.abs(here - usualPerKm) > 1.5 && Math.max(here, usualPerKm) > 1.5 * Math.min(here, usualPerKm);
    lines.push(!far ? "Your recent runs climb about as much per mile as this course."
      : `Your recent runs climb about ${perMile(usualPerKm)} ft a mile. This course climbs ${perMile(here)}, so ${here > usualPerKm ? "add some hills" : "you are used to more hills than it has"}.`);
  }
  return lines;
}

/** Whole-mile marks under the chart, then the finish. */
export function mileMarks(distanceKm: number): { label: string; at: number }[] {
  const total = inMiles(distanceKm);
  const step = total > 60 ? 20 : total > 20 ? 5 : total > 8 ? 3 : total > 4 ? 2 : 1;
  const marks = [];
  for (let mile = 0; mile < total - step * 0.6; mile += step) marks.push({ label: String(mile), at: mile / total });
  return [...marks, { label: `${Number(total.toFixed(1))} mi`, at: 1 }];
}

/** The profile as SVG paths in a box of this size, plus where any share of the distance sits on the line. */
export function drawCourse(course: Pick<CourseView, "heightsM" | "climbs">, distanceKm: number, width: number, height: number) {
  const { heightsM } = course;
  const low = Math.min(...heightsM), span = Math.max(Math.max(...heightsM) - low, LEAST_SPAN_M);
  // Room above for the climb numbers and a band of ground under the lowest point.
  const top = height * 0.25, ground = height * 0.16;
  const y = (meters: number) => height - ground - ((meters - low) / span) * (height - top - ground);
  const heightAt = (share: number) => {
    const x = Math.min(1, Math.max(0, share)) * (heightsM.length - 1), i = Math.min(heightsM.length - 2, Math.floor(x));
    return heightsM[i] + (heightsM[i + 1] - heightsM[i]) * (x - i);
  };
  const line = (from: number, to: number) => {
    const last = heightsM.length - 1;
    const inside = heightsM.map((_, i) => i / last).filter((share) => share > from && share < to);
    return [from, ...inside, to].map((share, i) => `${i ? "L" : "M"}${(share * width).toFixed(1)} ${y(heightAt(share)).toFixed(1)}`).join("");
  };
  const area = (from: number, to: number) => `${line(from, to)}L${(to * width).toFixed(1)} ${height}L${(from * width).toFixed(1)} ${height}Z`;
  const climbs = course.climbs.map((climb) => {
    const from = climb.fromKm / distanceKm, to = Math.min(1, (climb.fromKm + climb.km) / distanceKm);
    return { line: line(from, to), area: area(from, to), at: (from + to) / 2, top: y(Math.max(heightAt(from), heightAt(to))) };
  });
  return { line: line(0, 1), area: area(0, 1), climbs, heightAt, yAt: (share: number) => y(heightAt(share)) };
}
