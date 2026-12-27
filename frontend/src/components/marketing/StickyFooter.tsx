import type { ReactNode } from "react";

/**
 * Sticky footer reveal — adapted from olivierlarose/sticky-footer
 * (src/components/Footer1.jsx). The original mechanism is preserved exactly:
 * a position:relative, clip-path-clipped wrapper of footer height; inside it a
 * `100vh + height` spacer pulled up by -100vh; the footer itself is
 * `position: sticky; top: calc(100vh - height)`, so it stays pinned while the
 * spacer scrolls away and is revealed by the clip. The demo's Lenis smooth
 * scroll was page-level demo scaffolding and is intentionally not adopted
 * (native scroll keeps the app predictable). Height adapted 800px → 480px
 * for a compact SaaS footer; `children` is the footer content (the original's
 * Content.jsx role).
 */
export default function StickyFooter({ children, height = 480 }: { children: ReactNode; height?: number }) {
  return (
    <div
      className="relative"
      style={{ height, clipPath: "polygon(0% 0, 100% 0%, 100% 100%, 0 100%)" }}
    >
      <div className="relative -top-[100vh]" style={{ height: `calc(100vh + ${height}px)` }}>
        <div className="sticky" style={{ height, top: `calc(100vh - ${height}px)` }}>
          {children}
        </div>
      </div>
    </div>
  );
}
