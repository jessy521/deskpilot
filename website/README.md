# Lapwing website

Static marketing site for Lapwing. Vite + React + TypeScript + GSAP (ScrollTrigger). Plain CSS: tokens in
`src/styles/tokens.css`, CSS Modules per component.

```bash
npm install
npm run dev      # http://localhost:5173
npm run build    # static files in dist/, works from any folder (base "./")
SITE_URL=https://lapwing.club npm run build   # same, plus canonical link, sitemap and absolute share URLs
```

## Search engines and crawlers
`npm run build` renders the page to HTML in Node (`src/entry-server.tsx`, `scripts/prerender.mjs`), so crawlers,
link previews and visitors without JavaScript get the full text; the browser then hydrates it (`src/main.tsx`).
The build also adds structured data (the app, and the FAQ from `src/content/faq.ts`) and `robots.txt`. With
`SITE_URL` set it adds a canonical link, `sitemap.xml` and absolute `og:image` / `og:url`. Code that touches
`window` or `document` must stay inside effects (or behind a check), or the build's render step fails.

Guide pages for what people search for live in `public/<name>/index.html` and share `public/guide.css`; the build
puts every such folder in the sitemap. `public/b8ff95e3d074906a0779e50c04d60a46.txt` is the IndexNow key (it is meant to be public): after a
deploy it lets us tell Bing and other IndexNow search engines which pages changed.

## Design: paper and ink
Warm paper (`--paper`), navy ink (`--ink`) and amber (`--amber`) from the app icon. Headlines in Instrument Serif
with one italic amber word; everything else in Geist. The hero is an ink drawing made in code (no photos): a
browser window showing your Home PC live, with the phone leaning on it, the two ways into your computers. The
headline's last word cycles iPhone, Android, desktop. The page scrolls normally (nothing is pinned), and the nav
takes its colours from the section under it (`data-nav="ink" | "paper"`).

## Page order
1. Hero (`HeroCopy.tsx`, `Scene.tsx`): open your computer from any iPhone, Android or desktop.
2. Live screen (`Ready.tsx`): watch with sound, or take over yourself, shown with two real iPhone screenshots
   from `src/assets/` (private parts of the Mac's screen blurred).
3. Or from any desktop (`BrowserView.tsx`): real screenshots of the browser client and its Permissions dialog.
4. The assistant (`Agent.tsx`): say it or type it, and it does the whole job.
5. Use cases (`UseCases.tsx`): four choices, each a short story built only from today's features.
6. Access control (`Access.tsx`): per-device rules, and what happens when a device oversteps.
7. From anywhere, privately (`Reach.tsx`): all your computers, any network, end-to-end encrypted.
8. `Features.tsx`: everything else (a grid), and the comparison with remote desktop apps.
9. What's new (`WhatsNew.tsx`): dated changes from the git history, newest first.
10. Questions (`Faq.tsx`) and Get Lapwing (`Download.tsx`).
11. The footer (`Footer.tsx`).

`Page.tsx` runs the intro and the nav. The nav highlights the item for the section under it (`data-nav-link`); keep
each item's sections next to each other so the highlight doesn't flip back and forth. `Visuals.tsx` draws the small illustrations.

Every outside link lives in `src/links.ts`. The browser client, privacy and account-deletion pages are live; the
Mac and Windows downloads and the App Store and Play Store links are empty for now, and their buttons say
"coming soon" until you fill them in.
