"use client";

import type { CSSProperties, FormEvent, ReactNode } from "react";
import { useNearScreen } from "@/components/RouteShape";
import { StreetMap } from "@/components/StreetMap";
import { usePhoto } from "@/lib/photos";
import { fitRoute, startPoint } from "@/lib/route-fit";
import type { ActivitySummary, AreaPhoto } from "@/lib/types";

const WIDTH = 300;

function Place({ photo, src }: { photo: AreaPhoto; src?: string | null }) {
  // eslint-disable-next-line @next/next/no-img-element
  return <div className="run-photo">{src ? <img src={src} alt="" decoding="async" /> : null}<span>{photo.subject}</span></div>;
}

/** Where the photo's subject sits, so the part that shows is the part that matters. */
const focus = (photo?: AreaPhoto | null) => {
  const [x, y] = (photo?.focus ?? "").split(" ").map(parseFloat);
  return { "--focus-x": x || 50, "--focus-y": `${y || 50}%` };
};

/**
 * A run in one frame: a photo of the place and the route on its streets, parted by a line that leans like
 * the road in the logo. With `slide`, the line can be dragged to see more of either. If only one of the two
 * is known it fills the frame, and with neither there is no frame.
 */
export function RunPicture({ activity, tall = 200, slide = false }: { activity: ActivitySummary; tall?: number; slide?: boolean }) {
  const { ref, near } = useNearScreen();
  const src = usePhoto(near ? activity.scene?.photo : null);
  // A photo that can't be loaded leaves the frame to the map.
  const photo = near && src === null ? null : activity.scene?.photo;
  const points = activity.route && activity.route.length > 1 ? activity.route : null;
  if (!photo && !points) return null;
  const both = photo && points;
  const fit = points && fitRoute(points, WIDTH, tall, [both ? 88 : 24, 22], 400);
  const line = points && fit ? points.map(fit.project) : [];
  const slideTo = (event: FormEvent<HTMLInputElement>) => event.currentTarget.parentElement?.style.setProperty("--cut", event.currentTarget.value);
  return <div ref={ref} className="run-picture" data-both={both ? "" : undefined} style={{ ...focus(photo), aspectRatio: `${WIDTH} / ${tall}` } as CSSProperties}>
    {photo ? <Place photo={photo} src={src} /> : null}
    {fit ? <div className="run-map"><svg viewBox={`0 0 ${WIDTH} ${tall}`} preserveAspectRatio="xMidYMid slice" role="img" aria-label={`Route of ${activity.name}`}>
      <StreetMap start={near ? startPoint(activity.startLat, activity.startLon) : null} fit={fit} width={WIDTH} height={tall} extra={1.4} />
      <path className="run-line-edge" d={path(line)} />
      <path className="run-line" d={path(line)} pathLength={1} />
      <circle className="run-end" cx={line[line.length - 1][0]} cy={line[line.length - 1][1]} r="4.4" />
      <circle className="run-start" cx={line[0][0]} cy={line[0][1]} r="4" />
    </svg></div> : null}
    {both && slide ? <>
      <span className="run-knob" aria-hidden="true"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="m9 7-5 5 5 5M15 7l5 5-5 5" /></svg></span>
      <input type="range" min={14} max={86} step="any" defaultValue={50} aria-label="How much of the photo shows, the rest is the map" onInput={slideTo} />
    </> : null}
  </div>;
}

function path(line: [number, number][]) {
  return line.map(([x, y], index) => `${index ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
}

/** Today's place across the top of a card, for a day whose run hasn't happened yet. On a phone the note, when to go, sits in its other corner. */
export function PlacePicture({ photo, note }: { photo: AreaPhoto | null | undefined; note?: ReactNode }) {
  const src = usePhoto(photo);
  return photo && src !== null ? <div className="run-picture" data-band="" style={focus(photo) as CSSProperties}>
    <Place photo={photo} src={src} />
    {note ? <p className="run-note" aria-hidden="true">{note}</p> : null}
  </div> : null;
}
