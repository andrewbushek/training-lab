"use client";

import Link from "next/link";
import { CoachReview, useReviewClock } from "@/components/DailyCoach";
import { evidence } from "@/lib/daily-coach";
import { AskCoach } from "@/components/AskCoach";
import { Shell } from "@/components/Shell";
import { useLab } from "@/lib/api";
import { catalog } from "@/lib/catalog";
import { signed } from "@/lib/format";

// Coach is a conversation. Readiness, the week and notes are one tap away as
// links rather than tabs, so nothing sits between the athlete and the mic.
export default function CoachPage() {
  const today = useLab("/today", catalog.today);
  const live = today.source === "api";
  const now = useReviewClock();
  const info = evidence(today.data, now);
  const form = live && !info.stale && today.data.load?.date === today.data.date ? today.data.load?.tsb : null;
  // Garmin sends no recovery score here; Body Battery's peak is its recharge number.
  const wellness = live && info.hasBody ? today.data.wellness : null;
  const battery = wellness?.bodyBatteryHigh ?? wellness?.bodyBatteryLatest ?? null;
  return (
    <Shell meta={live ? today.data.meta : undefined} source={today.source} keepContent>
      <div className="coach-screen">
        <nav className="coach-links" aria-label="Coach context">
          {live && <CoachReview today={today.data} now={now} />}
          <Link href="/plan">This week’s plan</Link>
          <Link href="/load">{form == null ? "Form and load" : `Form ${signed(form)}`}</Link>
          <Link href="/recovery">{battery == null ? "Recovery" : `Body Battery ${battery}`}</Link>
          <Link href="/notes">Notes</Link>
        </nav>
        <AskCoach />
      </div>
    </Shell>
  );
}
