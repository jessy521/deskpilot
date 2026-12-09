// Runs after `vite build` and the server build (see "build" in package.json).
//  1. Renders the page to HTML and puts it inside <div id="root"> in dist/index.html.
//  2. Adds structured data (the app, and the FAQ) for search engines.
//  3. Writes robots.txt, and with SITE_URL set, a sitemap, a canonical link and absolute share URLs.
//
// Set SITE_URL to the site's public address when deploying, for example:
//   SITE_URL=https://lapwing.club npm run build
import { readFile, writeFile, rm } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const dist = `${root}dist/`;
const ssr = `${root}dist-ssr/`;
const site = (process.env.SITE_URL ?? '').replace(/\/+$/, '');

const { render, faq } = await import(`${ssr}entry-server.js`);
let html = await readFile(`${dist}index.html`, 'utf8');

const marker = '<div id="root"></div>';
if (!html.includes(marker)) throw new Error('dist/index.html has no empty root to fill');
html = html.replace(marker, `<div id="root">${render()}</div>`);

const description = html.match(/<meta\s+name="description"\s+content="([^"]*)"/)?.[1] ?? '';
const app = {
  '@context': 'https://schema.org',
  '@type': 'SoftwareApplication',
  name: 'Lapwing',
  applicationCategory: 'UtilitiesApplication',
  operatingSystem: 'macOS, Windows, iOS, Android, web browser',
  description,
  featureList: [
    'Remote desktop from a phone or any web browser',
    'AI assistant that carries out tasks by voice or text, with your approval',
    'Per-device access rules for folders and apps',
    'Live screen with sound and take-over by touch, mouse and keyboard',
    'End-to-end encryption',
    'Works with local Ollama models, free Gemini and Groq keys, or your own Claude key',
  ],
  ...(site && { url: `${site}/`, image: `${site}/og.png` }),
};
const faqPage = {
  '@context': 'https://schema.org',
  '@type': 'FAQPage',
  mainEntity: faq.map(({ q, a }) => ({ '@type': 'Question', name: q, acceptedAnswer: { '@type': 'Answer', text: a } })),
};
// Escape "<" so text can never close the script tag.
const ld = (data) => `<script type="application/ld+json">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>`;
let head = `    ${ld(app)}\n    ${ld(faqPage)}\n`;

if (site) {
  head += `    <link rel="canonical" href="${site}/" />\n    <meta property="og:url" content="${site}/" />\n`;
  html = html.replace('content="./og.png"', `content="${site}/og.png"`);
}
html = html.replace('</head>', `${head}  </head>`);
await writeFile(`${dist}index.html`, html);

await writeFile(`${dist}robots.txt`, `User-agent: *\nAllow: /\n${site ? `\nSitemap: ${site}/sitemap.xml\n` : ''}`);
if (site) {
  const today = new Date().toISOString().slice(0, 10);
  await writeFile(
    `${dist}sitemap.xml`,
    `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n  <url><loc>${site}/</loc><lastmod>${today}</lastmod></url>\n  <url><loc>${site}/iphone/</loc><lastmod>${today}</lastmod></url>\n  <url><loc>${site}/keys/</loc><lastmod>${today}</lastmod></url>\n</urlset>\n`,
  );
}

await rm(ssr, { recursive: true, force: true });
console.log(`prerendered dist/index.html (${Math.round(html.length / 1024)} KB)${site ? ` for ${site}` : '; set SITE_URL for a sitemap and canonical link'}`);
