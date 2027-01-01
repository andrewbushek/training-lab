"use client";

import { useEffect, useRef, useState } from "react";
import { canStartPull, movePull, PULL_THRESHOLD, type PullGesture } from "@/lib/pull-refresh";
import { refreshTrainingData, useRefresh } from "@/lib/refresh";

export function usePullRefresh(disabled: boolean) {
  const ref = useRef<HTMLElement>(null);
  const [distance, setDistance] = useState(0);
  const { busy, note } = useRefresh();
  useEffect(() => {
    const page = ref.current;
    if (!page || disabled || busy) { setDistance(0); return; }
    let gesture: PullGesture | null = null;
    const reset = () => { gesture = null; setDistance(0); };
    const start = (event: TouchEvent) => {
      reset();
      if (event.touches.length !== 1 || !canStartPull(event.target, page)) return;
      gesture = { x: event.touches[0].clientX, y: event.touches[0].clientY, distance: 0, locked: false };
    };
    const move = (event: TouchEvent) => {
      if (!gesture) return;
      if (event.touches.length !== 1 || page.scrollTop > 0 || window.scrollY > 0) { reset(); return; }
      gesture = movePull(gesture, event.touches[0].clientX, event.touches[0].clientY);
      if (!gesture) { reset(); return; }
      if (gesture.locked) {
        if (!event.cancelable) { reset(); return; }
        event.preventDefault();
        setDistance(gesture.distance);
      }
    };
    const end = () => {
      const ready = gesture && gesture.distance >= PULL_THRESHOLD;
      reset();
      if (ready) void refreshTrainingData();
    };
    page.addEventListener("touchstart", start, { passive: true });
    page.addEventListener("touchmove", move, { passive: false });
    page.addEventListener("touchend", end);
    page.addEventListener("touchcancel", reset);
    return () => {
      page.removeEventListener("touchstart", start);
      page.removeEventListener("touchmove", move);
      page.removeEventListener("touchend", end);
      page.removeEventListener("touchcancel", reset);
    };
  }, [busy, disabled]);
  return { ref, distance, busy, note, ready: distance >= PULL_THRESHOLD };
}
