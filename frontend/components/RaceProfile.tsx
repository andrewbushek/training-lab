"use client";

import Link from "next/link";
import { useId, useState } from "react";
import { climbWords, courseKind, courseRead, drawCourse, inFeet, inMiles, mileMarks } from "@/lib/course";
import type { CourseView, RaceRow, SavedCourse } from "@/lib/types";

const WIDTH = 1000;
const HEIGHT = 120;

/** The rise and fall of the race, each climb in red under the number it has in the list below.
 *  Drag, point or use the arrow keys to read the height at any mile. */
function Profile({ course, distanceKm, at, onRead }: { course: CourseView; distanceKm: number; at: number | null; onRead: (at: number | null) => void }) {
  const drawn = drawCourse(course, distanceKm, WIDTH, HEIGHT);
  const total = inMiles(distanceKm);
  const here = at ?? 0;
  const pointed = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    onRead(Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)));
  };
  const step = (total > 20 ? 0.5 : 0.1) / total;
  const keys: Record<string, number> = { ArrowLeft: here - step, ArrowDown: here - step, ArrowRight: here + step, ArrowUp: here + step, Home: 0, End: 1 };
  // Two climbs close together share the space of one number. The list still names both.
  const numbered = course.climbs.map((climb, i) => ({ climb, i })).sort((a, b) => b.climb.climbM - a.climb.climbM)
    .reduce<number[]>((kept, { i }) => (kept.every((other) => Math.abs(drawn.climbs[other].at - drawn.climbs[i].at) > 0.07) ? [...kept, i] : kept), []);
  return <div className="course-profile">
    <div className="course-chart" role="slider" tabIndex={0} aria-label="Height along the course" aria-valuemin={0} aria-valuemax={Number(total.toFixed(1))}
      aria-valuenow={Number((here * total).toFixed(1))} aria-valuetext={`Mile ${(here * total).toFixed(1)}, ${inFeet(drawn.heightAt(here))} feet`}
      onPointerDown={pointed} onPointerMove={pointed} onPointerLeave={(event) => { if (event.pointerType === "mouse") onRead(null); }} onBlur={() => onRead(null)}
      onKeyDown={(event) => { if (event.key in keys) { event.preventDefault(); onRead(Math.min(1, Math.max(0, keys[event.key]))); } }}>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} preserveAspectRatio="none" aria-hidden="true">
        <path className="course-ground" d={drawn.area} /><path className="course-top" d={drawn.line} />
        {drawn.climbs.map((climb, i) => <g key={i} data-climb=""><path className="course-ground" d={climb.area} /><path className="course-top" d={climb.line} /></g>)}
      </svg>
      {numbered.map((i) => <b key={i} aria-hidden="true" style={{ left: `${drawn.climbs[i].at * 100}%`, top: `${(drawn.climbs[i].top / HEIGHT) * 100}%` }}>{i + 1}</b>)}
      {at == null ? null : <i aria-hidden="true" style={{ left: `${at * 100}%`, "--dot": `${(drawn.yAt(at) / HEIGHT) * 100}%` } as React.CSSProperties} />}
    </div>
    <p className="course-miles" aria-hidden="true">{mileMarks(distanceKm).map((mark) => <span key={mark.label} style={{ left: `${mark.at * 100}%` }} data-end={mark.at === 1 ? "" : undefined}>{mark.label}</span>)}</p>
  </div>;
}

/** Where the heights come from, one tap away. */
function CourseSource({ race, course }: { race: RaceRow; course: CourseView }) {
  const { source } = course;
  const year = Number(race.date.slice(0, 4));
  const older = source.year != null && source.year < year;
  return <details className="course-source">
    <summary>{source.own ? "From the course file you added" : older ? `The ${source.year} course. ${year} may change` : `The ${source.year ?? "official"} course`}</summary>
    <p>{source.own ? "Heights come from your file." : <>Heights come from {source.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.label}</a> : source.label}. {older ? <>When the new course is out, add its file to this race in <Link href="/settings#set-races">Settings</Link> to replace it.</> : null}</>} Maps are rough, so read every figure as about right.</p>
    <p>Other sites may show a different total, because each leaves out small bumps in its own way. This app leaves out bumps under 7 ft. It names climbs of 20 ft or more that are steep enough to feel, with any small dips on the way up. Up to 21 ft of climbing a mile it calls a course flat, and over 42 ft hilly.</p>
  </details>;
}

function CourseBody({ race, course, main, usual, heading }: { race: RaceRow; course: CourseView; main: boolean; usual?: number | null; heading?: string }) {
  const [at, setAt] = useState<number | null>(null);
  // A folded course already says what kind it is, so there the line explains itself instead.
  const reading = at == null ? (heading ? courseKind(course) : "Slide along the line to read its height") : `Mile ${(at * inMiles(race.distanceKm)).toFixed(1)}, ${inFeet(drawCourse(course, race.distanceKm, WIDTH, HEIGHT).heightAt(at))} ft high`;
  return <>
    <header>{heading ? <h2 id={heading}>Course</h2> : null}<p>{reading}</p></header>
    <Profile course={course} distanceKm={race.distanceKm} at={at} onRead={setAt} />
    <dl className="act-facts course-facts">
      <div><dt>Climb</dt><dd><strong>{inFeet(course.climbM)}</strong> <small>ft</small></dd></div>
      <div><dt>Descent</dt><dd><strong>{inFeet(course.descentM)}</strong> <small>ft</small></dd></div>
      <div><dt>High point</dt><dd><strong>{inFeet(course.highM)}</strong> <small>ft</small></dd></div>
    </dl>
    {course.climbs.length ? <ol className="course-climbs" aria-label="Climbs">
      {course.climbs.map((climb, i) => { const words = climbWords(climb); return <li key={i}><b aria-hidden="true">{i + 1}</b><strong>{words.where}</strong><span>{words.what}</span><span>{climb.gradePct}%</span></li>; })}
    </ol> : null}
    <div className="course-read">{courseRead(course, race.distanceKm, usual).map((line) => <p key={line}>{line}</p>)}</div>
    {main ? <Link className="btn" href="/coach?ask=race">Ask Coach how to train for it</Link>
      : <p className="course-read">Make this your main race in <Link href="/settings#set-races">Settings</Link> and Coach will train you for this course.</p>}
    <CourseSource race={race} course={course} />
  </>;
}

/** The next race's course, or where to add one. A triathlon shows its courses leg by leg instead. */
export function RaceProfile({ race, main, usual }: { race: RaceRow; main: boolean; usual?: number | null }) {
  const title = useId();
  if (race.sport === "triathlon") return null;
  if (!race.course) return <Link className="course-add" href="/settings#set-races"><span><strong>Add the course</strong>See its climbs and train for them.</span><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 5l7 7-7 7" /></svg></Link>;
  return <section className="card race-profile" aria-labelledby={title}><CourseBody race={race} course={race.course} main={main} usual={usual} heading={title} /></section>;
}

/** The same reading for a race further down the list, one tap away. */
export function RaceProfileFold({ race, main, usual }: { race: RaceRow; main: boolean; usual?: number | null }) {
  if (race.sport === "triathlon") return null;
  if (!race.course) return main ? <Link className="race-ground" href="/settings#set-races">Add its course</Link> : null;
  return <details className="race-ground">
    <summary>{courseKind(race.course)}, {inFeet(race.course.climbM)} ft of climbing</summary>
    <div className="race-profile"><CourseBody race={race} course={race.course} main={main} usual={usual} /></div>
  </details>;
}

/** Just the line of the ground: for a triathlon leg, or to show that the right file was read. */
export function CourseLine({ course, distanceKm }: { course: Pick<SavedCourse, "heightsM">; distanceKm: number }) {
  const drawn = drawCourse({ heightsM: course.heightsM, climbs: [] }, distanceKm, WIDTH, HEIGHT);
  return <svg className="course-line" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} preserveAspectRatio="none" aria-hidden="true"><path className="course-ground" d={drawn.area} /><path className="course-top" d={drawn.line} /></svg>;
}
