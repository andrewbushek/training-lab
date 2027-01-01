"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { PhotoCard, PhotoThumb } from "@/components/PhotoCard";
import { CourseLine } from "@/components/RaceProfile";
import { inFeet } from "@/lib/course";
import { checkpoints, countdown, daysUntil, raceDistance } from "@/lib/races";
import { clock, dayWithYear, paceMi } from "@/lib/format";
import type { RaceRow, Scene } from "@/lib/types";

/** The countdown as a race bib: four pin holes, and the days left where the number goes. */
function RaceBib({ race, days, small = false }: { race: RaceRow; days: number; small?: boolean }) {
  const left = countdown(days);
  return <p className="race-bib" data-small={small ? "" : undefined} data-sport={race.sport === "triathlon" ? "triathlon" : "running"}>
    <strong data-word={left.unit ? undefined : ""}>{left.figure}</strong>
    <span>{left.unit || "Race day"}</span>
  </p>;
}

/** The next race, large, over a photo of its area or of where the runner trains. */
export function NextRace({ race, today, trainingScene, href }: { race: RaceRow; today: string; trainingScene?: Scene | null; href?: string }) {
  const own = race.scene?.photo;
  const photo = own ?? trainingScene?.photo;
  const card = <PhotoCard photo={photo} chip="Next up" caption={own || !photo ? undefined : `Photo: where you train, ${photo.subject}`} figure={<RaceBib race={race} days={daysUntil(race.date, today)} />}>
    <h2>{race.name}</h2>
    <p className="dotted"><span>{dayWithYear(race.date)}</span><span>{raceDistance(race)}</span></p>
  </PhotoCard>;
  return href ? <Link className="photo-link" href={href}>{card}</Link> : <article>{card}</article>;
}

export function RaceListRow({ race, today, children }: { race: RaceRow; today: string; children?: ReactNode }) {
  const days = daysUntil(race.date, today);
  return <li className="race-row">
    <div className="race-thumb"><PhotoThumb photo={race.scene?.photo} fallback={<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 21V4h12l-2.5 4L18 12H6" /></svg>} /></div>
    <div className="race-row-text">
      <h3>{race.name}</h3>
      <p>{dayWithYear(race.date)}</p>
      <p className="dotted"><span>{raceDistance(race)}</span>{race.goalSeconds ? <span>Goal {clock(race.goalSeconds)}</span> : null}</p>
    </div>
    {days >= 0 ? <RaceBib race={race} days={days} small /> : null}
    {children}
  </li>;
}

const LEG = { swimming: "Swim", cycling: "Bike", running: "Run" } as const;

/** A triathlon by its legs, each with its hills when their course is known, or when a runner passes each checkpoint at goal pace. */
export function RaceCourse({ race }: { race: RaceRow }) {
  const legs = race.sport === "triathlon" ? race.legs ?? [] : [];
  const marks = checkpoints(race);
  const parts = legs.length
    ? legs.map(leg => ({ sport: leg.sport, km: leg.distanceKm, label: `${Number(leg.distanceKm.toFixed(1))} km`, note: `${LEG[leg.sport]}${leg.goalSeconds ? ` · ${clock(leg.goalSeconds)}` : ""}`, course: leg.course }))
    : marks.map((mark, index) => ({ sport: "running", km: mark.km - (marks[index - 1]?.km ?? 0), label: mark.label, note: clock(mark.seconds), course: null }));
  if (!parts.length) return null;
  return <section className="card race-course" aria-labelledby="race-course-title">
    <header><h2 id="race-course-title">{legs.length ? "The distance" : "At goal pace"}</h2>{legs.length ? null : <p>{paceMi(race.goalSeconds! / race.distanceKm)} /mi</p>}</header>
    <ol>
      {parts.map(part => <li key={part.label} data-sport={part.sport} style={{ flexGrow: Math.sqrt(part.km) }}>{part.course ? <CourseLine course={part.course} distanceKm={part.km} /> : <i aria-hidden="true" />}<strong>{part.label}</strong><span>{part.note}</span>{part.course ? <span>{inFeet(part.course.climbM)} ft up</span> : null}</li>)}
    </ol>
  </section>;
}
