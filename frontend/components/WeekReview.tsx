"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { WeekSchedule } from "@/components/WeekSchedule";
import { ApiError, postJson, useLab } from "@/lib/api";
import { GRADE_LABEL, weekRange } from "@/lib/coach-notes";
import type { PlanResponse, ReviewResponse, WeekReview as Review } from "@/lib/types";

const NO_REVIEW: ReviewResponse = { review: null };

/**
 * Coach's Sunday review, shown on Plan: how the week went, what next week
 * should do, and a proposed week that is only saved when the runner accepts it.
 * If the review cannot be loaded, nothing is shown and Plan carries on.
 */
export function WeekReview() {
  const { data, source, reload } = useLab<ReviewResponse>("/review", NO_REVIEW);
  const [saved, setSaved] = useState<Review | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);

  const loaded = source === "api" ? data?.review ?? null : null;
  if (!loaded) return null;
  // The answer to "Use this plan" is newer than the copy that was loaded.
  const review = saved && saved.id === loaded.id ? saved : loaded;
  const proposal = review.accepted ? null : review.proposal;

  async function accept() {
    if (lock.current || review.accepted || !review.proposal || review.proposal.requestConflict) return;
    lock.current = true; setBusy(true); setError("");
    try {
      const result = await postJson<{ review: Review; plan: PlanResponse }>("/review/accept", { id: review.id });
      setSaved(result.review?.id === review.id ? { ...result.review, accepted: true } : { ...review, accepted: true });
      // Plan, Today and this review all reload from the server.
      window.dispatchEvent(new Event("training-lab-data-refresh"));
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        // The review changed or is no longer current. Say what the server said and show the latest.
        setError(cause.message);
        setSaved(null);
        reload();
      } else {
        setError("Could not confirm the plan was saved. Check the days below before trying again.");
      }
    } finally { lock.current = false; setBusy(false); }
  }

  return <section className="week-review" aria-labelledby="week-review-title">
    <h2 id="week-review-title">Your week in review</h2>
    <p className="week-review-grade"><strong>{GRADE_LABEL[review.grade] || "On plan"}</strong> <span>for {weekRange(review.weekStart)}</span></p>
    {review.summary ? <p className="week-review-text">{review.summary}</p> : null}
    {review.next ? <p className="week-review-text">{review.next}</p> : null}
    {proposal ? <div className="coach-proposal week-review-proposal" role="group" aria-labelledby="week-review-proposal-title">
      <h3 id="week-review-proposal-title">Coach’s plan for {weekRange(proposal.weekStart)}{proposal.targetMiles != null ? `, ${Math.round(proposal.targetMiles)} miles` : ""}</h3>
      {proposal.requestConflict ? <p className="coach-conflict" role="alert">What you asked for and what recovery allows don’t match yet. Talk it through with Coach before accepting. {proposal.forcedNote}</p> : null}
      <WeekSchedule plan={proposal} />
    </div> : null}
    {error ? <p className="error" role="alert">{error}</p> : null}
    <div className="week-review-actions">
      {proposal ? <button className="btn-ghost" type="button" disabled={busy || Boolean(proposal.requestConflict)} onClick={() => void accept()}>{busy ? "Saving…" : "Use this plan"}</button> : null}
      {review.accepted ? <span className="week-review-saved" role="status">Saved to your plan</span> : null}
      <Link href="/coach">Talk it through with Coach</Link>
    </div>
  </section>;
}
