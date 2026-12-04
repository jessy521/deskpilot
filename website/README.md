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
with one italic amber word; everything else in Geist. The hero is an ink drawing made in code (no photos): a
browser window showing your Home PC live, with the phone leaning on it, the two ways into your computers. The
headline's last word cycles iPhone, Android, desktop. The page scrolls normally (nothing is pinned), and the nav
takes its colours from the section under it (`data-nav="ink" | "paper"`).

## Page order
1. Hero (`HeroCopy.tsx`, `Scene.tsx`): open your computer from any iPhone, Android or desktop.
2. The assistant (`Agent.tsx`): say it or type it, and it does the whole job.
3. Live screen (`Ready.tsx`): watch with sound, or take over yourself.
4. Access control (`Access.tsx`): per-device rules, and what happens when a device oversteps.
5. From anywhere, privately (`Reach.tsx`): all your computers, any network, end-to-end encrypted.
6. `Features.tsx`: everything else (a grid), and the comparison with remote desktop apps.
7. Questions (`Faq.tsx`) and Get Lapwing (`Download.tsx`).
8. The footer (`Footer.tsx`).

`Page.tsx` runs the intro and the nav. The nav highlights the item for the section under it (`data-nav-link`); keep
each item's sections next to each other so the highlight doesn't flip back and forth. `Visuals.tsx` draws the small illustrations.

Every outside link lives in `src/links.ts`. The browser client, privacy and account-deletion pages are live; the
Mac and Windows downloads and the App Store and Play Store links are empty for now, and their buttons say
"coming soon" until you fill them in.
