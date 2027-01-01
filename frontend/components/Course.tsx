"use client";

// The route map and the split bars for one activity.
//
// Tracks are stored as meters east/north of the start. With the start point the
// streets around it are drawn underneath; without one the line stands alone.

import { useLayoutEffect, useRef, useState } from "react";
import { MapCredit, StreetMap } from "@/components/StreetMap";
import { fitRoute, type Start } from "@/lib/route-fit";

type Pace = number | null | undefined;

// Sorts each split into one of five steps against this session's own typical
// pace: 0 is the slowest, 2 is typical, 4 is the fastest. The middle split is
// the yardstick (not the mean), so a steady run with a fast finish stays at 2
// until the finish, and small wobbles do not light the route up.
export function paceLevels(paces: Pace[]): number[] {
  const usable = paces.filter((pace): pace is number => !!pace && pace > 0);
  if (!usable.length) return paces.map(() => 2);
  const sorted = [...usable].sort((a, b) => a - b);
  const mean = sorted.length % 2 ? sorted[(sorted.length - 1) / 2] : (sorted[sorted.length / 2 - 1] + sorted[sorted.length / 2]) / 2;
  const widest = Math.max(...usable.map((pace) => Math.abs(pace - mean)));
  const spread = Math.max(widest, mean * 0.05);
  return paces.map((pace) => {
    if (!pace || pace <= 0) return 2;
    const lean = Math.max(-1, Math.min(1, (mean - pace) / spread));
    return Math.round(lean * 2) + 2;
  });
}

export function hasPaceRange(paces: Pace[]): boolean {
  return paceLevels(paces).some((level) => level !== 2);
}

/** The size of the frame on screen, so the map can fill it exactly. */
function useFrame() {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 350, height: 262 });
  useLayoutEffect(() => {
    const frame = ref.current;
    if (!frame) return;
    const measure = () => {
      const width = frame.clientWidth, height = frame.clientHeight;
      if (width && height) setSize((old) => (old.width === width && old.height === height ? old : { width, height }));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(frame);
    return () => observer.disconnect();
  }, []);
  return { ref, ...size };
}

export function Course({
  polyline,
  paces,
  start: origin = null,
  label = "Route, colored by pace",
}: {
  polyline: number[][];
  paces: number[];
  start?: Start | null;
  label?: string;
}) {
  const { ref, width, height } = useFrame();
  if (!polyline || polyline.length < 2) return null;
  const fit = fitRoute(polyline, width, height, 36, 300);
  const projected = polyline.map(fit.project);
  const at = (index: number) => `${projected[index][0].toFixed(1)},${projected[index][1].toFixed(1)}`;

  // Match each stretch of the line to its split by distance covered.
  const lengths = projected.slice(1).map((point, index) => Math.hypot(point[0] - projected[index][0], point[1] - projected[index][1]));
  const total = lengths.reduce((sum, length) => sum + length, 0) || 1;
  const levels = paceLevels(paces);
  const runs: { level: number; d: string }[] = [];
  let covered = 0;
  for (let index = 1; index < projected.length; index += 1) {
    const middle = (covered + lengths[index - 1] / 2) / total;
    covered += lengths[index - 1];
    const level = levels.length ? levels[Math.min(levels.length - 1, Math.floor(middle * levels.length))] : 2;
    const last = runs[runs.length - 1];
    if (last && last.level === level) last.d += ` L${at(index)}`;
    else runs.push({ level, d: `M${at(index - 1)} L${at(index)}` });
  }
  const whole = projected.map((_, index) => `${index ? "L" : "M"}${at(index)}`).join(" ");
  const start = projected[0];
  const end = projected[projected.length - 1];
  const together = Math.hypot(start[0] - end[0], start[1] - end[1]) < 18;
  // Markers are zero-length strokes with round caps, so they keep one size on
  // screen however large the drawing is.
  const dot = (point: number[]) => `M${point[0].toFixed(1)},${point[1].toFixed(1)} l0.01,0`;
  const ranged = levels.some((level) => level !== 2);
  // Draw the faster stretches last so they sit on top where the route doubles back.
  const ordered = runs.map((run, index) => ({ ...run, index })).sort((a, b) => a.level - b.level || a.index - b.index);
  return (
    <figure className="route-hero" data-ranged={ranged ? "" : undefined}>
      <div className="route-canvas" ref={ref}>
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}>
          <StreetMap start={origin} fit={fit} width={width} height={height} extra={0.4} labelsAround={polyline} />
          <path className="route-casing" d={whole} />
          {ordered.map((run) => <path key={run.index} className="route-run" data-pace={run.level} d={run.d} />)}
          {together ? (
            <g className="route-marker is-both">
              <path className="marker-halo" d={dot(start)} />
              <path className="marker-outer" d={dot(start)} />
              <path className="marker-inner" d={dot(start)} />
              <path className="marker-core" d={dot(start)} />
            </g>
          ) : (
            <>
              <g className="route-marker is-finish">
                <path className="marker-halo" d={dot(end)} />
                <path className="marker-outer" d={dot(end)} />
              </g>
              <g className="route-marker is-start">
                <path className="marker-halo" d={dot(start)} />
                <path className="marker-outer" d={dot(start)} />
                <path className="marker-inner" d={dot(start)} />
              </g>
            </>
          )}
        </svg>
      </div>
      <div className="route-legend">
        {together ? (
          <span className="route-legend-item"><i className="legend-mark is-both" aria-hidden="true" /><span>Start and finish</span></span>
        ) : (
          <>
            <span className="route-legend-item"><i className="legend-mark is-start" aria-hidden="true" /><span>Start</span></span>
            <span className="route-legend-item"><i className="legend-mark is-finish" aria-hidden="true" /><span>Finish</span></span>
          </>
        )}
        {ranged ? (
          <span className="route-legend-item route-scale"><span>Slower</span><i className="pace-ramp" aria-hidden="true" /><span>Faster</span></span>
        ) : null}
      </div>
      {origin ? <MapCredit /> : null}
    </figure>
  );
}

// A final piece shorter than a kilometre is labelled by where it ends, such as 10.4.
function partial(row: { distanceMeters?: number | null }): boolean {
  return row.distanceMeters != null && row.distanceMeters > 0 && row.distanceMeters < 950;
}
function splitEnd(row: { km: number; distanceMeters?: number | null }): string {
  return (row.km - 1 + (row.distanceMeters || 0) / 1000).toFixed(1);
}

// One bar per split. A longer bar is a faster split; the color steps match the route.
export function SplitBars({
  splits,
  pace,
}: {
  splits: { km: number; pacePerKmSeconds: number | null; hr: number | null; distanceMeters?: number | null }[];
  pace: (secondsPerKm: number | null) => string;
}) {
  const rows = splits.filter((split) => split.pacePerKmSeconds && split.pacePerKmSeconds > 0);
  if (!rows.length) return null;
  const levels = paceLevels(rows.map((row) => row.pacePerKmSeconds));
  const fastest = Math.min(...rows.map((row) => row.pacePerKmSeconds as number));
  const anyHr = rows.some((row) => row.hr);
  return (
    <div className="split-table" data-hr={anyHr ? "yes" : "no"}>
      <div className="split-row split-head" aria-hidden="true">
        <span>Km</span>
        <span />
        <span>Pace /mi</span>
        {anyHr ? <span>Heart rate</span> : null}
      </div>
      <ol className="split-list">
        {rows.map((row, index) => {
          const seconds = row.pacePerKmSeconds as number;
          const width = Math.max(30, 100 * (1 - 2.2 * ((seconds - fastest) / fastest)));
          return (
            <li key={row.km}>
              <div className="split-row" data-pace={levels[index]} data-fastest={seconds === fastest && levels[index] !== 2 ? "yes" : undefined}>
                <span className="split-km">{partial(row) ? <><span className="sr-only">Final part, to kilometre </span>{splitEnd(row)}</> : <><span className="sr-only">Kilometre </span>{row.km}</>}</span>
                <span className="split-track" aria-hidden="true"><i style={{ width: `${width.toFixed(1)}%` }} /></span>
                <span className="split-pace">{pace(seconds)}<span className="sr-only"> per mile</span></span>
                {anyHr ? <span className="split-hr">{row.hr ? Math.round(row.hr) : "–"}<span className="sr-only"> beats per minute</span></span> : null}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
