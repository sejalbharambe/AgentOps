import { useEffect, useRef, useState, type FocusEvent, type PointerEvent } from 'react';

/** How long a tap keeps the effect visible on touch screens. */
const TOUCH_HOLD_MS = 350;

/** Merges mouse hover, keyboard focus and touch presses into one `active` flag. */
export function useInteractionState(disabled: boolean) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pressed, setPressed] = useState(false);
  const releaseTimer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(releaseTimer.current), []);

  // Drop stale state when disabled, so re-enabling never leaves a stuck hover.
  if (disabled && (hovered || focused || pressed)) {
    setHovered(false);
    setFocused(false);
    setPressed(false);
  }

  const hover = (event: PointerEvent<HTMLButtonElement>): void => {
    if (!disabled && event.pointerType !== 'touch') setHovered(true);
  };

  const handlers = {
    onPointerEnter: hover,
    onPointerMove: hover,
    onPointerLeave: (): void => setHovered(false),
    onPointerDown: (event: PointerEvent<HTMLButtonElement>): void => {
      if (disabled || event.pointerType !== 'touch') return;
      window.clearTimeout(releaseTimer.current);
      setPressed(true);
    },
    onPointerUp: (event: PointerEvent<HTMLButtonElement>): void => {
      if (event.pointerType !== 'touch') return;
      window.clearTimeout(releaseTimer.current);
      releaseTimer.current = window.setTimeout(() => setPressed(false), TOUCH_HOLD_MS);
    },
    onPointerCancel: (): void => {
      window.clearTimeout(releaseTimer.current);
      setPressed(false);
    },
    onFocus: (event: FocusEvent<HTMLButtonElement>): void => {
      // Keyboard focus only: a mouse click must not leave the button stuck in its hover state.
      if (event.currentTarget.matches(':focus-visible')) setFocused(true);
    },
    onBlur: (): void => setFocused(false),
  };

  return {
    active: !disabled && (hovered || focused || pressed),
    hovered: !disabled && hovered,
    handlers,
  };
}
