# Lapwing website

Static marketing site for Lapwing. Vite + React + TypeScript + GSAP (ScrollTrigger). Plain CSS: tokens in
`src/styles/tokens.css`, CSS Modules per component.

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # static files in dist/, works from any folder (base "./")
```

## Design: paper and ink
Warm paper (`--paper`), navy ink (`--ink`) and amber (`--amber`) from the app icon. Headlines in Instrument Serif
with one italic amber word; everything else in Geist. The hero is an ink drawing made in code (no photos), and the
scroll goes paper → ink (second screen) → paper (features) → ink window opening onto paper (closing) → ink footer.
The nav takes its colours from the section under it (`data-nav="ink" | "paper"`).

## Where things are
- `components/Page.tsx`: loading, the intro, the pinned "through the phone" scroll transition, and the nav colours.
- `components/Scene.tsx`: the ink drawing (sun, hills, lapwings, laptop, paper plane) in a 4096 × 2640 box.
- `components/PhoneFace.tsx`: the phone, mapped onto the scene with `matrix3d` (`lib/card.ts` has its corners).
- `components/Portal.tsx`: the phone turning, its amber rim and ink fill growing past the screen.
- `components/HeroCopy.tsx`, `Ready.tsx`: copy for the first two screens.
- `components/Features.tsx`: feature panels (horizontal pinned scroll on desktop), the "everything else" grid,
  and the three setup steps. `Visuals.tsx` draws the panel illustrations in CSS.
- `components/Closing.tsx`, `Footer.tsx`: the download section and the footer.

Download links all point to `#` for now.
