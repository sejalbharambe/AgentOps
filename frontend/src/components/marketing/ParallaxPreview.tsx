"use client";
import { useRef, type ReactNode } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";

/**
 * Scroll parallax — adapted from olivierlarose/background-image-parallax
 * (src/components/Section.jsx). Original mechanism preserved: useScroll bound
 * to the section container with offset ["start end", "end start"], driving a
 * y transform (-10% → 10%) on an oversized inner layer clipped by the section
 * (clip-path polygon). Adaptation notes: the full-bleed stock photo layer
 * becomes the existing AgentOps dashboard-preview card inside a slightly
 * oversized, scaled inner layer (range reduced to ±14px so product UI text
 * stays readable); mix-blend overlay text from the demo is not used.
 */
export default function ParallaxPreview({ children }: { children: ReactNode }) {
  const container = useRef<HTMLDivElement>(null);
  const reduceMotion = useReducedMotion();
  const { scrollYProgress } = useScroll({
    target: container,
    offset: ["start end", "end start"],
  });
  const y = useTransform(scrollYProgress, [0, 1], ["-14px", "14px"]);

  if (reduceMotion) return <div>{children}</div>;

  return (
    <div
      ref={container}
      className="relative overflow-hidden rounded-2xl"
      style={{ clipPath: "polygon(0% 0, 100% 0%, 100% 100%, 0 100%)" }}
    >
      <motion.div style={{ y }} className="relative scale-[1.04]">
        {children}
      </motion.div>
    </div>
  );
}
