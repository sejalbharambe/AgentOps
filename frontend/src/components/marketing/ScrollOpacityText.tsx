"use client";
import { useRef, type ReactNode } from "react";
import { motion, useReducedMotion, useScroll, useTransform, type MotionValue } from "framer-motion";

/**
 * Scroll-linked per-word opacity — adapted from olivierlarose/text-opacity-scroll
 * (src/components/Word.jsx + style.module.scss). Each word renders three times:
 * the layout word, an absolutely-positioned 20%-opacity "shadow" copy, and a
 * motion copy whose opacity tracks scroll progress across that word's range.
 * The useScroll offset ("start 0.9" → "start 0.25") and range math are the
 * original implementation. SCSS classes became Tailwind utilities; types added.
 * Falls back to plain text under prefers-reduced-motion.
 */
function Word({ children, progress, range }: { children: ReactNode; progress: MotionValue<number>; range: [number, number] }) {
  const opacity = useTransform(progress, range, [0, 1]);
  return (
    <span className="relative mr-3 mt-3 inline-block">
      <span className="absolute opacity-20" aria-hidden="true">{children}</span>
      <motion.span style={{ opacity }}>{children}</motion.span>
    </span>
  );
}

export default function ScrollOpacityText({ text, className }: { text: string; className?: string }) {
  const container = useRef<HTMLParagraphElement>(null);
  const reduceMotion = useReducedMotion();
  const { scrollYProgress } = useScroll({
    target: container,
    offset: ["start 0.9", "start 0.25"],
  });

  if (reduceMotion) return <p className={className}>{text}</p>;

  const words = text.split(" ");
  return (
    <p ref={container} className={className}>
      {words.map((word, i) => {
        const start = i / words.length;
        const end = start + 1 / words.length;
        return (
          <Word key={i} progress={scrollYProgress} range={[start, end]}>
            {word}
          </Word>
        );
      })}
    </p>
  );
}
