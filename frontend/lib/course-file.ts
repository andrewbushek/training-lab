// Reads a race's course file (GPX) on this device and keeps only how high the ground is along
// the way. No position leaves the browser: the server gets a list of heights and nothing else.
import type { SavedCourse } from "@/lib/types";

export const MAX_COURSE_FILE = 15_000_000;
/** How far a route may be from the race's distance and still be its course. The server uses the same limits. */
const FIT_KM = 0.5;
const FIT_SHARE = 0.06;
const SPACING_M = 100;
const FEWEST = 50;
const MOST = 400;

type Point = { lat: number; lon: number; height: number };

export const courseFits = (courseKm: number, raceKm: number) => Math.abs(courseKm - raceKm) <= Math.max(FIT_KM, raceKm * FIT_SHARE);

function metersBetween(a: Point, b: Point): number {
  const rad = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lon - a.lon) * rad) / 2) ** 2;
  return 12_742_000 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Every route in the file. One file can hold several, such as the half and the full. */
function routes(text: string): Point[][] {
  const block = (tag: string) => text.match(new RegExp(`<(?:\\w+:)?${tag}[\\s>][\\s\\S]*?</(?:\\w+:)?${tag}>`, "g")) ?? [];
  const found = block("trk").length ? block("trk") : block("rte");
  return found.map((route) => [...route.matchAll(/<(?:\w+:)?(?:trkpt|rtept)\b([^>]*)>([\s\S]*?)(?=<(?:\w+:)?(?:trkpt|rtept)\b|$)/g)].map(([, place, rest]) => ({
    lat: Number(place.match(/\blat\s*=\s*["']([^"']*)/)?.[1] || NaN),
    lon: Number(place.match(/\blon\s*=\s*["']([^"']*)/)?.[1] || NaN),
    height: Number(rest.match(/<(?:\w+:)?ele>\s*([^<\s]+)/)?.[1] ?? NaN),
  })).filter((point) => Number.isFinite(point.lat) && Number.isFinite(point.lon)));
}

/** Evenly spaced heights for a race of this distance. Throws a message the runner can act on. */
export function courseFromGpx(text: string, distanceKm: number): SavedCourse {
  if (!/<(?:\w+:)?gpx[\s>]/i.test(text)) throw Error("Choose a GPX file. Race sites and route apps offer one next to the course map.");
  const measured = routes(text).filter((points) => points.length > 1).map((points) => {
    let far = 0;
    const along = points.map((point, i) => (far += i ? metersBetween(points[i - 1], point) : 0));
    return { points, along, total: far, off: Math.abs(far / 1000 - distanceKm) };
  });
  if (!measured.length) throw Error("There is no route in this file.");
  const { points, along, total } = measured.reduce((best, route) => (route.off < best.off ? route : best));
  const miles = (km: number) => (km / 1.609344).toFixed(1);
  if (!courseFits(total / 1000, distanceKm)) throw Error(`This route is ${miles(total / 1000)} miles and the race is ${miles(distanceKm)}. Choose the file for the race’s own distance.`);
  const known = points.map((point, i) => ({ at: along[i], height: point.height })).filter((point) => Number.isFinite(point.height));
  if (known.length < Math.max(20, points.length * 0.8) || known.every((point) => point.height === known[0].height)) throw Error("This file doesn’t have enough heights in it to show the hills. Try another file for the same course.");

  const count = Math.min(MOST, Math.max(FEWEST, Math.round((distanceKm * 1000) / SPACING_M) + 1));
  const step = total / (count - 1);
  // Each height is the average around its mark: files carry a point every few meters, and each one wobbles.
  const sum = new Array<number>(count).fill(0), seen = new Array<number>(count).fill(0);
  for (const { at, height } of known) { const i = Math.min(count - 1, Math.round(at / step)); sum[i] += height; seen[i]++; }
  let next = 0;
  const heightsM = sum.map((value, i) => {
    if (seen[i]) return value / seen[i];
    const at = i * step;
    while (next < known.length - 1 && known[next].at < at) next++;
    const after = known[next], before = known[Math.max(0, next - 1)];
    return after.at > before.at ? before.height + ((after.height - before.height) * Math.min(1, Math.max(0, (at - before.at) / (after.at - before.at)))) : after.height;
  }).map((height) => Math.round(height * 10) / 10);
  return { distanceKm: Math.round(total / 10) / 100, heightsM };
}
