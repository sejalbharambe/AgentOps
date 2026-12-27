# Animation Source Inspection Report (Premium UI Enhancement)

Inspected 2026-12-27. All six GitHub repositories were cloned and read at the
commit available that day; the uploaded Creative Buttons files were inspected
directly. None of the six repositories contains a LICENSE file; attribution
comments are preserved in each integrated component and listed here. Integration
is limited to the public marketing landing page (`frontend/src/app/page.tsx`).
The authenticated dashboard is untouched.

| # | Animation | Source inspected | Original files identified | Integration target |
|---|-----------|------------------|---------------------------|--------------------|
| 1 | Creative Buttons | Uploaded files (CreativeButton.tsx/.css, animations.ts, useInteractionState.ts, index.ts, demo) | `CreativeButton.tsx`, `CreativeButton.css`, `animations.ts`, `useInteractionState.ts`, `index.ts` — dependency-free (WAAPI fill + CSS roll/dot), built-in magnetic + reduced-motion handling | Landing primary/secondary CTAs (hero, integrations, pricing) |
| 2 | Text Gradient Scroll Opacity | github.com/olivierlarose/text-opacity-scroll | `src/components/Word.jsx` (per-word scroll opacity w/ shadow layer), `Paragraph.jsx`, `Character.jsx`, `style.module.scss` | Statement paragraph on landing ("Every execution…") using the Word variant verbatim mechanism |
| 3 | Sticky Footer | github.com/olivierlarose/sticky-footer | `src/components/Footer1.jsx` (sticky reveal: clip-path wrapper + `h-[calc(100vh+800px)]` spacer + sticky inner), `Footer2.jsx` (fixed variant), `Content.jsx`; Lenis in demo page only | Landing footer via Footer1 mechanism (CSS-only; Lenis not adopted — demo smooth-scroll, would hijack app scroll) |
| 4 | Awwwards Landing Page | github.com/olivierlarose/awwwards-landing-page | `components/Description/{index.jsx,animation.js}` (masked word slide-up), `components/Landing` (GSAP marquee), `Preloader`, `Projects`, `SlidingImages`, `Header/nav` | **Selective:** Description masked-word reveal for section headings. Not adopted: GSAP marquee, Preloader, locomotive-scroll, project hover imagery (heavy, off-brand for a calm SaaS page; would need GSAP + locomotive-scroll) |
| 5 | Awwwards Side Menu | github.com/olivierlarose/awwwards-side-menu | `Header/index.jsx` (open/closed size variants 480×650 ↔ 100×40, ease [0.76,0,0.24,1]), `Header/Nav/{index.jsx,anim.js,data.js}` (perspective + slideIn variants), `Header/Button/index.jsx` (Menu/Close perspective slider), SCSS | Public marketing header menu (all viewports; inline links remain on lg+). Colors adapted lime→zinc-900/white; mechanics/timing unchanged |
| 6 | Background Image Parallax | github.com/olivierlarose/background-image-parallax | `components/Section.jsx` (useScroll target, y −10%→10% on oversized fixed layer, clip-path), `Intro.jsx` | Dashboard-preview section: same y-transform on an oversized inner layer (product UI instead of a stock photo) |
| 7 | Magnetic Button | github.com/olivierlarose/magnetic-button | `components/framer.jsx` (framer-motion spring 150/15/0.1, recenter math) and `components/gsap.jsx` (GSAP quickTo elastic) | Hero CTAs using the repo's **framer-motion variant** (avoids a second animation library); mouse-only by construction (touch-safe) |
| 8 | Mask Entry | Not provided yet | — | **Pending** — documented, not invented/substituted |

## Files reused (verbatim mechanism/code)
- `CreativeButton/*` — copied as uploaded (only import paths unchanged; it is self-contained).
- Side-menu `anim.js` variants (`perspective`, `slideIn`) and Header open/closed variants — copied, values unchanged.
- Text-opacity `Word`/`Char` range math and shadow-layer structure — copied.
- Magnetic `framer.jsx` handler math + spring transition — copied.
- Sticky-footer `Footer1` class structure (clip-path + calc heights + sticky) — copied with AgentOps footer content/height.

## Files adapted (mechanism preserved, TS/Tailwind/brand adaptation)
- SCSS modules → Tailwind utilities + scoped inline styles (no global CSS additions beyond the uploaded CreativeButton.css, which is component-scoped under `.cb`).
- JS/JSX → TSX with types; `useReducedMotion` guards added (fall back to static render).
- Parallax: stock-photo layer → existing dashboard preview markup inside the oversized moving layer.
- Sticky footer height 800px → 480px to match a compact SaaS footer; content replaced with AgentOps links.

## New files created
`frontend/src/components/marketing/{Magnetic,ScrollOpacityText,RevealWords,ParallaxPreview,SideMenu,StickyFooter}.tsx` + `CreativeButton/` (5 uploaded files).

## Dependencies
- **Installed:** `framer-motion@^11` (single library; used by sources 2, 4-selective, 5, 6, 7-framer — all originals already depend on it).
- **Not installed (deliberate):** `gsap` (magnetic repo ships a framer variant; landing marquee rejected), `lenis`/`locomotive-scroll` (demo smooth-scroll only; rejected to avoid scroll hijacking inside the app), `sass` (originals' SCSS converted to Tailwind).

## Potential conflicts checked
- AgentOps had **no** animation library installed (no GSAP/Framer/Lenis) — no version conflicts.
- React 18.3 + Next 14.2 — framer-motion 11 is compatible.
- CreativeButton.css is namespaced (`.cb*`, `:where()` defaults) — no global leakage; imported only by the component.
- All animation components are client components used only on the marketing landing page; dashboard routes import none of them.

---

# Day–Night Toggle (interactive-day-night-toggle)

Inspected 2026-12-27 — repository cloned at commit `c47d84e`
(`github.com/HamzehGhoreyshi/interactive-day-night-toggle`). Plain HTML/CSS/JS,
**zero dependencies**, no build step. **License: MIT © 2026 Hamzeh** (notice
preserved in the integrated files; no licensing blocker).

## Original files identified

| File | Role |
|---|---|
| `index.html` | The `<button class="toggle" role="switch">` structure: pill, stars SVG (12 star groups, `--i`/`--t` custom props), shooting-star span, knob-track → halo + knob → sun + moon (3 craters), 3 cloud SVG layers, sr-only label. (Credits footer + favicon links are demo-page scaffolding.) |
| `style.css` | All motion: `:root` tokens (sky/sun/moon/cloud/star colors, `--spring-soft`/`--spring-bouncy` `linear()` spring curves, eases), bezel pill + inner shadow, sun rotate/fade under moon eclipse, knob-track `translateX(54.14cqw)` spring travel, halo light-band ripples, cloud sink/drift, star twinkle keyframes, shooting star, container-query `cqw` sizing from one `--size` token (530×243 shape), hover/active/focus states, `prefers-reduced-motion` fade fallback, `.preload` no-transition first paint. |
| `script.js` | ~40 lines: flips `is-night`/`is-day` + `aria-checked`/`aria-label` on click, knob squash-and-stretch WAAPI keyframes (800ms, reduced-motion guarded), double-rAF preload removal. Optional demo extras: GitHub star-count fetch and favicon sun/moon swap (README marks the footer/star code optional). |
| `assets/`, `icons/` | Demo screenshots/GIF and favicon files — not part of the toggle animation; not reused. |

## Integration decision (before adaptation)

- Reuse `style.css` toggle rules with values/timing/springs unchanged, and the
  `index.html` button markup + `script.js` click logic (state flip, WAAPI
  squash, preload guard) converted to JSX/TSX in the existing `ThemeToggle`
  (`frontend/src/components/theme.tsx`), which already runs on both the public
  landing header and the authenticated dashboard layout. No layout files change.
- The animation controls AgentOps' existing theme state (unchanged
  `localStorage["agentops_theme"]` + `documentElement.classList["dark"]` +
  `prefers-color-scheme` fallback); `is-night`/`is-day` classes mirror that state.
- Necessary adaptations only: namespace all selectors/tokens/keyframes under
  `.ao-daynight` (original uses generic class names, `:root` tokens, and a
  global `*` reduced-motion reset — scoping prevents app-wide side effects);
  set the original `--size` token to navbar scale (64px desktop / 48px mobile —
  the README-documented sizing mechanism); convert cloud drift `-7px` (sized
  for the 530px demo) to proportional `-1.32cqw`; omit demo scaffolding
  (page stage/credits footer/body gradient overlay, star-count fetch, favicon
  swap); use Tailwind's `sr-only` for the screen-reader label.
- Dependencies added: none.
