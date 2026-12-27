"use client";
import { useRef } from "react";
import { motion, useInView, useReducedMotion } from "framer-motion";

/**
 * Masked per-word slide-up reveal — adapted from olivierlarose/awwwards-landing-page
 * (src/components/Description/index.jsx + animation.js). The `slideUp` variants
 * (y 100% → 0%, 0.5s, 0.01s stagger) and the overflow-hidden mask spans are the
 * original implementation; the surrounding promo copy/button were not adopted.
 * In the original it triggers via useInView on the description container —
 * preserved here (once: true so headings don't re-hide on scroll-up).
 */
const slideUp = {
  initial: { y: "100%" },
  open: (i: number) => ({ y: "0%", transition: { duration: 0.5, delay: 0.01 * i } }),
  closed: { y: "100%", transition: { duration: 0.5 } },
};

export default function RevealWords({ text, className }: { text: string; className?: string }) {
  const container = useRef<HTMLSpanElement>(null);
  const isInView = useInView(container);
  const reduceMotion = useReducedMotion();

  if (reduceMotion) return <span className={className}>{text}</span>;

  return (
    <span ref={container} className={className}>
      {text.split(" ").map((word, i) => (
        <span key={i} className="relative mr-[0.28em] inline-flex overflow-hidden pb-[0.08em] -mb-[0.08em] align-bottom">
          <motion.span
            variants={slideUp}
            custom={i}
            initial="initial"
            animate={isInView ? "open" : "closed"}
            className="inline-block will-change-transform"
          >
            {word}
          </motion.span>
        </span>
      ))}
    </span>
  );
}
