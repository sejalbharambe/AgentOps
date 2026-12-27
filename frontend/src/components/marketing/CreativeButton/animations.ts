/** Framework-free animation helpers. Each call is scoped to one element, so buttons never share state. */

/** translateY values (percent of the fill's own height). PARKED_BELOW must match `.cb__fill` in the CSS. */
const PARKED_BELOW = 76;
const EXITED_ABOVE = -76;

const DEFAULT_DURATION_MS = 500;
const EASING = 'cubic-bezier(0.22, 1, 0.36, 1)';

export interface FillAnimation {
  setActive(active: boolean): void;
  destroy(): void;
}

export function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/** Reads --cb-duration so CSS stays the single source of timing. */
function readDuration(element: HTMLElement): number {
  const value = getComputedStyle(element).getPropertyValue('--cb-duration').trim();
  const amount = Number.parseFloat(value);
  if (!Number.isFinite(amount)) return DEFAULT_DURATION_MS;
  return value.endsWith('ms') ? amount : amount * 1000;
}

const toTransform = (offset: number): string => `translate3d(0, ${offset}%, 0)`;

/**
 * Curved fill: rises from below on enter, continues out through the top on leave.
 * Every change starts from the position currently on screen, so reversals never jump.
 */
export function createFillAnimation(element: HTMLElement): FillAnimation {
  let running: Animation | null = null;

  const readOffset = (): number => {
    const { transform } = getComputedStyle(element);
    if (transform === 'none' || element.offsetHeight === 0) return PARKED_BELOW;
    return (new DOMMatrixReadOnly(transform).m42 / element.offsetHeight) * 100;
  };

  const place = (offset: number): void => {
    element.style.transform = toTransform(offset);
  };

  const stop = (): void => {
    running?.cancel();
    running = null;
  };

  return {
    setActive(active) {
      let from = readOffset(); // read before cancelling, or the live position is lost
      stop();

      if (prefersReducedMotion() || typeof element.animate !== 'function') {
        place(active ? 0 : PARKED_BELOW);
        return;
      }

      // A fill that already left through the top must come back from below.
      if (active && from <= EXITED_ABOVE + 1) from = PARKED_BELOW;

      // Nothing to wipe away if the fill never appeared.
      if (!active && from >= PARKED_BELOW - 1) {
        place(PARKED_BELOW);
        return;
      }

      const to = active ? 0 : EXITED_ABOVE;
      place(to);
      running = element.animate(
        [{ transform: toTransform(from) }, { transform: toTransform(to) }],
        { duration: readDuration(element), easing: EASING },
      );
      if (!active) running.onfinish = () => place(PARKED_BELOW);
    },
    destroy: stop,
  };
}

/** Current `translate` of an element, including a transition that is still running. */
function readTranslate(element: HTMLElement): [number, number] {
  const [x, y] = getComputedStyle(element).getPropertyValue('translate').split(' ').map(Number.parseFloat);
  return [x || 0, y || 0];
}

/** Pulls the element toward the pointer by writing --cb-mx and --cb-my. */
export function moveMagnet(element: HTMLElement, clientX: number, clientY: number, strength: number): void {
  if (prefersReducedMotion()) return;
  const rect = element.getBoundingClientRect();
  // Remove the offset already applied so the button's movement does not feed back into itself.
  const [currentX, currentY] = readTranslate(element);
  const safeStrength = Math.min(Math.max(strength, 0), 0.5);
  const x = (clientX - (rect.left - currentX + rect.width / 2)) * safeStrength;
  const y = (clientY - (rect.top - currentY + rect.height / 2)) * safeStrength;
  element.style.setProperty('--cb-mx', `${x}px`);
  element.style.setProperty('--cb-my', `${y}px`);
}

export function resetMagnet(element: HTMLElement): void {
  element.style.removeProperty('--cb-mx');
  element.style.removeProperty('--cb-my');
}
