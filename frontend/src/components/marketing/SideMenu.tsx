"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";

/**
 * Expanding side menu — adapted from olivierlarose/awwwards-side-menu
 * (src/components/Header/{index.jsx,Button/index.jsx,Nav/{index.jsx,anim.js,data.js}}).
 * Preserved verbatim: the open/closed size variants (480×650 ↔ 100×40 with
 * -25px offsets, 0.75s tween, ease [0.76, 0, 0.24, 1], 0.35s close delay),
 * the `perspective` and `slideIn` link variants, and the Menu/Close
 * perspective-text slider button. Adaptations: brand colors (zinc-950/white
 * instead of lime/black), panel capped at 92vw/88vh for small screens,
 * single-page anchors + auth links instead of demo pages, real <Link>s
 * (the demo's motion.div href was unwired), Escape-to-close, aria-expanded,
 * and instant transitions under prefers-reduced-motion.
 */
const EASE = [0.76, 0, 0.24, 1] as const;

const perspective = {
  initial: { opacity: 0, rotateX: 90, translateY: 80, translateX: -20 },
  enter: (i: number) => ({
    opacity: 1,
    rotateX: 0,
    translateY: 0,
    translateX: 0,
    transition: { duration: 0.65, delay: 0.5 + i * 0.1, ease: [0.215, 0.61, 0.355, 1], opacity: { duration: 0.35 } },
  }),
  exit: { opacity: 0, transition: { duration: 0.5, type: "linear" as const, ease: EASE } },
};

const slideIn = {
  initial: { opacity: 0, y: 20 },
  enter: (i: number) => ({
    opacity: 1,
    y: 0,
    transition: { duration: 0.5, delay: 0.75 + i * 0.1, ease: [0.215, 0.61, 0.355, 1] },
  }),
  exit: { opacity: 0, transition: { duration: 0.5, type: "tween" as const, ease: "easeInOut" } },
};

const LINKS = [
  { title: "Features", href: "#features" },
  { title: "How it works", href: "#how" },
  { title: "Integrations", href: "#integrations" },
  { title: "Pricing", href: "#pricing" },
  { title: "FAQ", href: "#faq" },
];
const FOOTER_LINKS = [
  { title: "Log in", href: "/login" },
  { title: "Get started", href: "/signup" },
  { title: "Privacy", href: "/privacy" },
  { title: "Terms", href: "/terms" },
];

export default function SideMenu() {
  const [isActive, setIsActive] = useState(false);
  const reduceMotion = useReducedMotion();

  useEffect(() => {
    if (!isActive) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setIsActive(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isActive]);

  const menu = {
    open: {
      width: 480,
      height: 650,
      top: -25,
      right: -25,
      transition: { duration: reduceMotion ? 0.01 : 0.75, type: "tween" as const, ease: EASE },
    },
    closed: {
      width: 100,
      height: 40,
      top: 0,
      right: 0,
      transition: { duration: reduceMotion ? 0.01 : 0.75, delay: reduceMotion ? 0 : 0.35, type: "tween" as const, ease: EASE },
    },
  };

  return (
    <div className="relative h-10 w-[100px] shrink-0">
      <motion.div
        className="absolute right-0 top-0 overflow-hidden rounded-[25px] bg-zinc-950 text-white shadow-2xl shadow-zinc-950/20"
        style={{ maxWidth: "92vw", maxHeight: "calc(100vh - 2rem)", overflowY: isActive ? "auto" : undefined }}
        variants={menu}
        animate={isActive ? "open" : "closed"}
        initial="closed"
      >
        <AnimatePresence>
          {isActive && <Nav onNavigate={() => setIsActive(false)} />}
        </AnimatePresence>
      </motion.div>
      <MenuButton isActive={isActive} toggleMenu={() => setIsActive(!isActive)} />
    </div>
  );
}

function Nav({ onNavigate }: { onNavigate: () => void }) {
  return (
    <div className="flex h-full flex-col justify-between px-8 pt-24 pb-10 sm:px-10 sm:pt-[100px] sm:pb-[50px]">
      <div className="flex flex-col gap-[10px]">
        {LINKS.map((link, i) => (
          <div key={`b_${i}`} className="[perspective:120px] [perspective-origin:bottom]">
            <motion.div custom={i} variants={perspective} initial="initial" animate="enter" exit="exit">
              <Link href={link.href} onClick={onNavigate} className="text-4xl font-medium text-white no-underline sm:text-[46px] sm:leading-[1.05]">
                {link.title}
              </Link>
            </motion.div>
          </div>
        ))}
      </div>
      <motion.div className="flex flex-wrap">
        {FOOTER_LINKS.map((link, i) => (
          <motion.div variants={slideIn} custom={i} initial="initial" animate="enter" exit="exit" key={`f_${i}`} className="mt-[5px] w-1/2">
            <Link href={link.href} onClick={onNavigate} className="text-sm text-zinc-300 no-underline hover:text-white">
              {link.title}
            </Link>
          </motion.div>
        ))}
      </motion.div>
    </div>
  );
}

function MenuButton({ isActive, toggleMenu }: { isActive: boolean; toggleMenu: () => void }) {
  return (
    <div className="absolute right-0 top-0 h-10 w-[100px] cursor-pointer overflow-hidden rounded-[25px]">
      <motion.div
        className="relative h-full w-full"
        animate={{ top: isActive ? "-100%" : "0%" }}
        transition={{ duration: 0.5, type: "tween", ease: EASE }}
      >
        <div className="group h-full w-full bg-zinc-950" onClick={toggleMenu} role="button" tabIndex={0}
          aria-expanded={isActive} aria-label="Open menu"
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleMenu(); } }}>
          <PerspectiveText label="Menu" />
        </div>
        <div className="group h-full w-full bg-white" onClick={toggleMenu} role="button" tabIndex={0}
          aria-expanded={isActive} aria-label="Close menu"
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggleMenu(); } }}>
          <PerspectiveText label="Close" />
        </div>
      </motion.div>
    </div>
  );
}

function PerspectiveText({ label }: { label: string }) {
  return (
    <div className="flex h-full w-full flex-col items-center justify-center [transform-style:preserve-3d] transition-transform duration-700 ease-[cubic-bezier(0.76,0,0.24,1)] group-hover:[transform:rotateX(90deg)]">
      <p className="m-0 transition-all duration-700 ease-[cubic-bezier(0.76,0,0.24,1)] group-hover:-translate-y-full group-hover:opacity-0">{label}</p>
      <p className="absolute m-0 translate-y-[9px] opacity-0 transition-all duration-700 ease-[cubic-bezier(0.76,0,0.24,1)] [transform-origin:bottom_center] [transform:rotateX(-90deg)_translateY(9px)] group-hover:opacity-100">{label}</p>
    </div>
  );
}
