'use client';

import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  type ButtonHTMLAttributes,
  type CSSProperties,
  type ReactNode,
} from 'react';
import { createFillAnimation, moveMagnet, resetMagnet, type FillAnimation } from './animations';
import { useInteractionState } from './useInteractionState';
import './CreativeButton.css';

export type CreativeButtonVariant = 'fill' | 'roll' | 'dot';
export type CreativeButtonSize = 'sm' | 'md' | 'lg';

export interface CreativeButtonColors {
  background?: string;
  text?: string;
  border?: string;
  /** Accent used by the hover effect. */
  fill?: string;
  /** Text color on top of the accent. */
  fillText?: string;
}

export interface CreativeButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** Button label. Keep it non-interactive: `roll` and `dot` render a hidden visual copy. */
  children: ReactNode;
  variant?: CreativeButtonVariant;
  size?: CreativeButtonSize;
  colors?: CreativeButtonColors;
  /** Pull the button toward the mouse pointer. */
  magnetic?: boolean;
  /** 0 to 0.5 */
  magneticStrength?: number;
}

const COLOR_VARIABLES: Record<keyof CreativeButtonColors, string> = {
  background: '--cb-bg',
  text: '--cb-text',
  border: '--cb-border',
  fill: '--cb-fill',
  fillText: '--cb-fill-text',
};

function buildStyle(colors?: CreativeButtonColors, style?: CSSProperties): CSSProperties {
  const variables: Record<string, string> = {};
  for (const key of Object.keys(COLOR_VARIABLES) as (keyof CreativeButtonColors)[]) {
    const value = colors?.[key];
    if (value) variables[COLOR_VARIABLES[key]] = value;
  }
  return { ...variables, ...style } as CSSProperties;
}

export const CreativeButton = forwardRef<HTMLButtonElement, CreativeButtonProps>(function CreativeButton(
  {
    children,
    variant = 'fill',
    size = 'md',
    colors,
    magnetic = false,
    magneticStrength = 0.25,
    className,
    style,
    disabled = false,
    type = 'button',
    onPointerEnter,
    onPointerMove,
    onPointerLeave,
    onPointerDown,
    onPointerUp,
    onPointerCancel,
    onFocus,
    onBlur,
    ...rest
  },
  forwardedRef,
) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  const fillRef = useRef<HTMLSpanElement>(null);
  const fillAnimation = useRef<FillAnimation | null>(null);
  const { active, hovered, handlers } = useInteractionState(disabled);
  const magnetEngaged = magnetic && hovered;

  useImperativeHandle(forwardedRef, () => buttonRef.current as HTMLButtonElement, []);

  // Create and clean up this instance's animation.
  useEffect(() => {
    const element = fillRef.current;
    if (!element) return undefined;
    const animation = createFillAnimation(element);
    fillAnimation.current = animation;
    return () => {
      animation.destroy();
      fillAnimation.current = null;
    };
  }, [variant]);

  useEffect(() => {
    fillAnimation.current?.setActive(active);
  }, [active, variant]);

  useEffect(() => {
    if (!magnetEngaged && buttonRef.current) resetMagnet(buttonRef.current);
  }, [magnetEngaged]);

  return (
    <button
      {...rest}
      ref={buttonRef}
      type={type}
      disabled={disabled}
      className={['cb', `cb--${variant}`, `cb--${size}`, className].filter(Boolean).join(' ')}
      style={buildStyle(colors, style)}
      data-active={active ? '' : undefined}
      onPointerEnter={(event) => {
        onPointerEnter?.(event);
        handlers.onPointerEnter(event);
      }}
      onPointerMove={(event) => {
        onPointerMove?.(event);
        handlers.onPointerMove(event);
        if (magnetic && !disabled && event.pointerType === 'mouse') {
          moveMagnet(event.currentTarget, event.clientX, event.clientY, magneticStrength);
        }
      }}
      onPointerLeave={(event) => {
        onPointerLeave?.(event);
        handlers.onPointerLeave();
      }}
      onPointerDown={(event) => {
        onPointerDown?.(event);
        handlers.onPointerDown(event);
      }}
      onPointerUp={(event) => {
        onPointerUp?.(event);
        handlers.onPointerUp(event);
      }}
      onPointerCancel={(event) => {
        onPointerCancel?.(event);
        handlers.onPointerCancel();
      }}
      onFocus={(event) => {
        onFocus?.(event);
        handlers.onFocus(event);
      }}
      onBlur={(event) => {
        onBlur?.(event);
        handlers.onBlur();
      }}
    >
      {variant === 'fill' && <span ref={fillRef} className="cb__fill" aria-hidden="true" />}

      <span className="cb__content">
        {variant === 'roll' ? (
          <span className="cb__mask">
            <span className="cb__label">{children}</span>
            <span className="cb__label cb__label--clone" aria-hidden="true">
              {children}
            </span>
          </span>
        ) : (
          children
        )}
      </span>

      {variant === 'dot' && (
        <span className="cb__flood" aria-hidden="true">
          <span className="cb__flood-content">
            {children}
            <svg className="cb__arrow" viewBox="0 0 16 16" fill="none" focusable="false">
              <path d="M2 8h11M9 4l4 4-4 4" stroke="currentColor" strokeWidth="1.5" />
            </svg>
          </span>
        </span>
      )}
    </button>
  );
});
