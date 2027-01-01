"use client";

import { useEffect, useRef, useState } from "react";
import { StreetMap } from "@/components/StreetMap";
import { fitRoute, startPoint } from "@/lib/route-fit";
import type { ActivitySummary } from "@/lib/types";

const SIZE = 100;

/** True once the element is close to the screen, so a long log only loads maps for the rows being read. */
export function useNearScreen() {
  const ref = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  useEffect(() => {
    const element = ref.current;
    if (!element || near) return;
    if (typeof IntersectionObserver === "undefined") { setNear(true); return; }
    const observer = new IntersectionObserver((entries) => { if (entries.some((entry) => entry.isIntersecting)) setNear(true); }, { rootMargin: "300px" });
    observer.observe(element);
    return () => observer.disconnect();
  }, [near]);
  return { ref, near };
}

/** A run as a small square map: its line over the main streets and parks, or the line alone when there is no map. */
export function RouteThumb({ activity, className = "" }: { activity: Pick<ActivitySummary, "name" | "route" | "startLat" | "startLon">; className?: string }) {
  const { ref, near } = useNearScreen();
  const points = activity.route;
  if (!points || points.length < 2) {
    return <div className={`route-shape is-empty ${className}`} aria-hidden="true">
      <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><path d="M4 18c3-6 5 2 8-4s4-8 8-8"/><circle cx="4" cy="18" r="1.4"/><circle cx="20" cy="6" r="1.4"/></svg>
    </div>;
  }
  const fit = fitRoute(points, SIZE, SIZE, 16, 400);
  const projected = points.map(fit.project);
  const line = projected.map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const [startX, startY] = projected[0], [endX, endY] = projected[projected.length - 1];
  return <div ref={ref} className={`route-shape ${className}`}>
    <svg viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label={`Route of ${activity.name}`}>
      <StreetMap start={near ? startPoint(activity.startLat, activity.startLon) : null} fit={fit} width={SIZE} height={SIZE} />
      <path className="route-casing" d={line} />
      <path className="route-line" d={line} />
      <circle className="route-end" cx={endX} cy={endY} r="3.6" />
      <circle className="route-start" cx={startX} cy={startY} r="3.6" />
    </svg>
  </div>;
}
