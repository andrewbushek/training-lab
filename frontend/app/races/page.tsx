"use client";

import Link from "next/link";
import { useState } from "react";
import { PhotoCredits } from "@/components/PhotoCard";
import { NextRace, RaceCourse, RaceListRow } from "@/components/RaceCards";
import { RaceProfile, RaceProfileFold } from "@/components/RaceProfile";
import { Shell } from "@/components/Shell";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { localToday, splitRaces } from "@/lib/races";
import type { TodayResponse } from "@/lib/types";

export default function RacesPage() {
  const { data, source } = useLab<TodayResponse>("/today", catalog.today);
  const [past, setPast] = useState(false);
  const today = localToday();
  const board = data.raceBoard;
  const races = splitRaces(board?.races ?? [], today);
  const [next, ...later] = races.upcoming;
  // The plan builds toward the chosen race, or the nearest one when none is chosen.
  const main = board?.primaryRaceId ?? next?.id;
  const usual = board?.trainingClimbPerKm;
  return <Shell meta={data.meta} source={source}>
    <div className="races">
      <header className="races-top"><h1>My races</h1><Link className="round-btn" href="/settings#set-races" aria-label="Add a race"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></Link></header>
      {source === "loading" ? null : <>
        <div className="seg" role="group" aria-label="Which races">
          <button type="button" className={past ? undefined : "on"} aria-pressed={!past} onClick={() => setPast(false)}>Upcoming <span>{races.upcoming.length}</span></button>
          <button type="button" className={past ? "on" : undefined} aria-pressed={past} onClick={() => setPast(true)}>Past <span>{races.past.length}</span></button>
        </div>
        {past
          ? races.past.length ? <ul className="race-rows">{races.past.map(race => <RaceListRow key={race.id} race={race} today={today} />)}</ul>
            : <p className="empty">Races move here once their date has passed.</p>
          : next ? <div className="races-board" data-split={later.length ? "" : undefined}>
            <div className="races-next">
              <NextRace race={next} today={today} trainingScene={board?.trainingScene} />
              <RaceProfile race={next} main={next.id === main} usual={usual} />
              <RaceCourse race={next} />
              <div className="race-links">
                <Link className="btn btn-white" href="/plan"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="5" width="16" height="15" rx="3" /><path d="M4 10h16M9 3v4M15 3v4" /></svg>Training plan</Link>
                <Link className="btn btn-white" href="/settings#set-races"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h5M18 3l3 3-8.5 8.5L9 15l.5-3.5z" /></svg>Edit races</Link>
              </div>
            </div>
            {later.length ? <section className="races-later" aria-labelledby="races-later">
              <div className="section-head"><h2 id="races-later">After that</h2><p>{later.length} {later.length === 1 ? "race" : "races"}</p></div>
              <ul className="race-rows">{later.map(race => <RaceListRow key={race.id} race={race} today={today}><RaceProfileFold race={race} main={race.id === main} usual={usual} /></RaceListRow>)}</ul>
            </section> : null}
          </div> : <p className="empty">No races ahead. <Link href="/settings#set-races">Add your next one in Settings</Link> to start the countdown.</p>}
      </>}
      <PhotoCredits photos={[...(board?.races ?? []).map(race => race.scene?.photo), board?.trainingScene?.photo]} />
    </div>
  </Shell>;
}
