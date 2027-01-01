// Chooses which place names a small map shows, and where.

export type MapName = { x: number; y: number; text: string; rank: number };
export type PlacedLabel = { x: number; y: number; text: string };

const MOST = 5;
const EDGE = 6;
const HALF_HEIGHT = 9;
/** How far the start and finish dots reach out from the ends of the route. */
const DOT = 12;
/** How far a name may step aside for the route before it would point at the wrong place. */
const FARTHEST = 44;
const halfWidth = (text: string) => text.length * 3.6 + 4;

type Spot = { left: number; right: number; top: number; bottom: number };

/** Whether a line from a to b passes through the spot. */
function crosses([ax, ay]: number[], [bx, by]: number[], { left, right, top, bottom }: Spot): boolean {
  let from = 0, to = 1;
  for (const [step, room] of [[ax - bx, ax - left], [bx - ax, right - ax], [ay - by, ay - top], [by - ay, bottom - ay]]) {
    if (step === 0) { if (room < 0) return false; continue; }
    if (step < 0) from = Math.max(from, room / step); else to = Math.min(to, room / step);
  }
  return from <= to;
}

/** Best known first. A name the route runs through moves just beside it, or is left out when that is too far. */
export function placeLabels(names: MapName[], route: number[][], width: number, height: number): PlacedLabel[] {
  const taken: (PlacedLabel & { half: number })[] = [];
  const dots = route.length ? [route[0], route[route.length - 1]] : [];
  const free = (x: number, y: number, half: number) => {
    // The text is drawn on its baseline, so its middle sits a little higher.
    const middle = y - 4.5;
    if (x - half < EDGE || x + half > width - EDGE || middle - HALF_HEIGHT < EDGE || middle + HALF_HEIGHT > height - EDGE) return false;
    if (taken.some((other) => Math.abs(other.x - x) < other.half + half + 8 && Math.abs(other.y - y) < 26)) return false;
    if (dots.some(([dotX, dotY]) => Math.abs(dotX - x) < half + DOT && Math.abs(dotY - middle) < HALF_HEIGHT + DOT)) return false;
    const spot = { left: x - half - 5, right: x + half + 5, top: middle - HALF_HEIGHT - 3, bottom: middle + HALF_HEIGHT + 3 };
    return !route.some((point, index) => index > 0 && crosses(route[index - 1], point, spot));
  };
  for (const { x, y, text } of [...names].sort((a, b) => a.rank - b.rank)) {
    if (taken.length === MOST) break;
    if (taken.some((other) => other.text === text)) continue;
    const half = halfWidth(text);
    const steps = [[0, 0]];
    for (let away = 8; away <= FARTHEST; away += 6) steps.push([away, 0], [-away, 0], [0, away], [0, -away]);
    const step = steps.find(([dx, dy]) => free(x + dx, y + dy, half));
    if (step) taken.push({ x: x + step[0], y: y + step[1], text, half });
  }
  return taken.map(({ x, y, text }) => ({ x, y, text }));
}
