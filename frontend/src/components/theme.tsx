"use client";
import * as React from "react";
import "./theme/day-night-toggle.css";

/**
 * Theme toggle — AgentOps theme state with the Day/Night animation reused from
 * https://github.com/HamzehGhoreyshi/interactive-day-night-toggle
 * (index.html button markup + script.js click/preload logic @ c47d84e,
 * MIT License — Copyright (c) 2026 Hamzeh; full notice in day-night-toggle.css).
 *
 * The markup below is the original <button class="toggle" role="switch"> block
 * (pill, stars SVG, shooting star, knob/sun/moon/craters, 3 cloud layers).
 * script.js behavior preserved: the click flips is-night/is-day mirrored onto
 * aria-checked/aria-label, the knob squash-and-stretch WAAPI keyframes run on
 * click (reduced-motion guarded), and transitions are suppressed on first paint
 * via the `preload` class removed after a double rAF.
 *
 * AgentOps integration (the animation controls the existing theme system):
 * is-night/is-day mirror the same state as the `dark` class on <html> and the
 * persisted localStorage["agentops_theme"] preference, initialized from
 * prefers-color-scheme when no saved preference exists — unchanged.
 * A window event + storage listener keep multiple toggle instances (landing
 * header, dashboard sidebar/topbar) and other tabs in sync.
 * Demo-only script.js extras (GitHub star-count fetch, favicon swap) omitted.
 */

const THEME_KEY = "agentops_theme";
const THEME_EVENT = "agentops-theme-change";

export function ThemeToggle() {
  const [dark, setDark] = React.useState(false);
  const [preloaded, setPreloaded] = React.useState(true);
  const knobRef = React.useRef<HTMLSpanElement>(null);

  React.useEffect(() => {
    const saved = localStorage.getItem(THEME_KEY);
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const isDark = saved ? saved === "dark" : prefersDark;
    setDark(isDark);
    document.documentElement.classList.toggle("dark", isDark);

    // Original script.js: skip transitions on first paint, enable after (double rAF)
    let raf2 = 0;
    const raf1 = requestAnimationFrame(() => {
      raf2 = requestAnimationFrame(() => setPreloaded(false));
    });

    const onTheme = (e: Event) => {
      const next = (e as CustomEvent<boolean>).detail;
      setDark(next);
      document.documentElement.classList.toggle("dark", next);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key !== THEME_KEY) return;
      const next = e.newValue === "dark";
      setDark(next);
      document.documentElement.classList.toggle("dark", next);
    };
    window.addEventListener(THEME_EVENT, onTheme);
    window.addEventListener("storage", onStorage);
    return () => {
      cancelAnimationFrame(raf1);
      cancelAnimationFrame(raf2);
      window.removeEventListener(THEME_EVENT, onTheme);
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const toggle = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem(THEME_KEY, next ? "dark" : "light");
    window.dispatchEvent(new CustomEvent<boolean>(THEME_EVENT, { detail: next }));

    // Original script.js: squash-and-stretch on the knob while it travels
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      knobRef.current?.animate(
        [
          { transform: "scale(1, 1)" },
          { transform: "scale(1.14, .88)", offset: 0.25 },
          { transform: "scale(.94, 1.06)", offset: 0.55 },
          { transform: "scale(1.02, .98)", offset: 0.75 },
          { transform: "scale(1, 1)" },
        ],
        { duration: 800, easing: "ease-out" },
      );
    }
  };

  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      aria-label={dark ? "Night mode" : "Day mode"}
      onClick={toggle}
      className={`toggle ao-daynight ${dark ? "is-night" : "is-day"}${preloaded ? " preload" : ""}`}
    >
      <span className="pill">
        <span className="layer sky-night" />

        {/* Stars: sparkles + tiny dots. Outer <g> places each star; inner .star animates.
            --i staggers the entry, --t sets twinkle speed. (Original index.html SVG.) */}
        <svg className="layer stars" viewBox="0 0 530 243" aria-hidden="true">
          <g transform="translate(70 70) scale(7)"><g className="star" style={{ "--i": 0, "--t": "3.2s" } as React.CSSProperties}><path d="M0 -1 Q0.12 -0.12 1 0 Q0.12 0.12 0 1 Q-0.12 0.12 -1 0 Q-0.12 -0.12 0 -1Z" /></g></g>
          <g transform="translate(160 92) scale(5)"><g className="star" style={{ "--i": 1, "--t": "2.6s" } as React.CSSProperties}><path d="M0 -1 Q0.12 -0.12 1 0 Q0.12 0.12 0 1 Q-0.12 0.12 -1 0 Q-0.12 -0.12 0 -1Z" /></g></g>
          <g transform="translate(232 72) scale(6)"><g className="star" style={{ "--i": 2, "--t": "3.8s" } as React.CSSProperties}><path d="M0 -1 Q0.12 -0.12 1 0 Q0.12 0.12 0 1 Q-0.12 0.12 -1 0 Q-0.12 -0.12 0 -1Z" /></g></g>
          <g transform="translate(250 160) scale(8)"><g className="star" style={{ "--i": 3, "--t": "3.1s" } as React.CSSProperties}><path d="M0 -1 Q0.12 -0.12 1 0 Q0.12 0.12 0 1 Q-0.12 0.12 -1 0 Q-0.12 -0.12 0 -1Z" /></g></g>
          <g transform="translate(120 175) scale(5)"><g className="star" style={{ "--i": 4, "--t": "2.9s" } as React.CSSProperties}><path d="M0 -1 Q0.12 -0.12 1 0 Q0.12 0.12 0 1 Q-0.12 0.12 -1 0 Q-0.12 -0.12 0 -1Z" /></g></g>
          <g transform="translate(48 130)"><g className="star" style={{ "--i": 5, "--t": "2.2s" } as React.CSSProperties}><circle r="2.4" /></g></g>
          <g transform="translate(110 40)"><g className="star" style={{ "--i": 6, "--t": "2.7s" } as React.CSSProperties}><circle r="1.8" /></g></g>
          <g transform="translate(200 130)"><g className="star" style={{ "--i": 7, "--t": "3.4s" } as React.CSSProperties}><circle r="2.2" /></g></g>
          <g transform="translate(296 108)"><g className="star" style={{ "--i": 8, "--t": "2.4s" } as React.CSSProperties}><circle r="1.6" /></g></g>
          <g transform="translate(180 205)"><g className="star" style={{ "--i": 9, "--t": "3s" } as React.CSSProperties}><circle r="1.8" /></g></g>
          <g transform="translate(82 205)"><g className="star" style={{ "--i": 10, "--t": "2.5s" } as React.CSSProperties}><circle r="1.6" /></g></g>
          <g transform="translate(288 45)"><g className="star" style={{ "--i": 11, "--t": "3.6s" } as React.CSSProperties}><circle r="1.4" /></g></g>
        </svg>

        <span className="shooting" />

        <span className="knob-track">
          <span className="halo" />
          <span className="knob" ref={knobRef}>
            <span className="sun" />
            <span className="moon">
              <span className="crater c1" />
              <span className="crater c2" />
              <span className="crater c3" />
            </span>
          </span>
        </span>

        {/* Clouds: three layers, back (blue) → front (near white). Each is a cluster of circles.
            Fill uses the original CSS variables via style so var() resolves reliably. */}
        <svg className="cloud cloud-1" viewBox="0 0 530 243" aria-hidden="true">
          <g style={{ fill: "var(--cloud-1)" }}>
            <circle cx="230" cy="232" r="42" />
            <circle cx="310" cy="205" r="48" />
            <circle cx="388" cy="172" r="54" />
            <circle cx="462" cy="110" r="70" />
            <circle cx="528" cy="48" r="72" />
            <circle cx="480" cy="262" r="100" />
            <circle cx="540" cy="150" r="60" />
          </g>
        </svg>
        <svg className="cloud cloud-2" viewBox="0 0 530 243" aria-hidden="true">
          <g style={{ fill: "var(--cloud-2)" }}>
            <circle cx="180" cy="248" r="40" />
            <circle cx="262" cy="228" r="44" />
            <circle cx="345" cy="212" r="46" />
            <circle cx="428" cy="180" r="54" />
            <circle cx="505" cy="118" r="66" />
            <circle cx="548" cy="62" r="58" />
            <circle cx="500" cy="252" r="90" />
          </g>
        </svg>
        <svg className="cloud cloud-3" viewBox="0 0 530 243" aria-hidden="true">
          <g style={{ fill: "var(--cloud-3)" }}>
            <circle cx="118" cy="268" r="42" />
            <circle cx="200" cy="254" r="42" />
            <circle cx="285" cy="246" r="44" />
            <circle cx="370" cy="238" r="46" />
            <circle cx="452" cy="208" r="52" />
            <circle cx="530" cy="150" r="66" />
            <circle cx="510" cy="262" r="85" />
          </g>
        </svg>
      </span>

      <span className="sr-only">Toggle day and night</span>
    </button>
  );
}
