export const PULL_THRESHOLD = 72;
export type PullGesture = { x: number; y: number; distance: number; locked: boolean };

export function movePull(gesture: PullGesture, x: number, y: number): PullGesture | null {
  const dx = Math.abs(x - gesture.x);
  const dy = y - gesture.y;
  // Once horizontal or upward intent is clear, don't hijack this gesture later.
  if (dy < -4 || (!gesture.locked && dx > 8 && dx >= dy)) return null;
  const locked = gesture.locked || (dy > 10 && dy > dx * 1.5);
  return { ...gesture, locked, distance: locked ? Math.min(110, Math.max(0, dy * 0.55)) : 0 };
}

export function canStartPull(target: EventTarget | null, container: HTMLElement): boolean {
  if (!(target instanceof Element) || container.scrollTop > 0 || window.scrollY > 0) return false;
  // Links, buttons and icons cover most of every screen, so a pull may start on
  // them: a tap never moves far enough to lock the gesture. Typing, sliders and
  // anything that scrolls sideways (checked below) still keep their own touch.
  if (target.closest("input,textarea,select,dialog,[contenteditable]:not([contenteditable='false']),[role='slider'],[data-no-pull-refresh],canvas,video,audio")) return false;
  for (let node = target; node !== container; node = node.parentElement!) {
    if (!node || !container.contains(node)) return false;
    const css = getComputedStyle(node);
    if ((/(auto|scroll)/.test(css.overflowY) && node.scrollHeight > node.clientHeight) ||
        (/(auto|scroll)/.test(css.overflowX) && node.scrollWidth > node.clientWidth)) return false;
  }
  return true;
}
