// Runs after `vite build` and the server build (see "build" in package.json).
//  1. Renders the page to HTML and puts it inside <div id="root"> in dist/index.html.
//  2. Adds structured data (the app, and the FAQ) for search engines.
//  3. Writes robots.txt, and with SITE_URL set, a sitemap, a canonical link and absolute share URLs.
//
// Set SITE_URL to the site's public address when deploying, for example:
//   SITE_URL=https://lapwing.club npm run build
import { existsSync } from 'node:fs';
import { readFile, readdir, writeFile, rm } from 'node:fs/promises';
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
  offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
  ...(site && { url: `${site}/`, image: `${site}/og.png` }),
};
// Tells search engines the site's name, and that this Lapwing is software (not the bird).
const website = {
  '@context': 'https://schema.org',
  '@type': 'WebSite',
  name: 'Lapwing',
  alternateName: ['Lapwing Remote Desktop', 'lapwing.club'],
  url: `${site}/`,
  publisher: { '@type': 'Organization', name: 'Lapwing', url: `${site}/`, logo: `${site}/apple-touch-icon.png` },
};
const faqPage = {
  '@context': 'https://schema.org',
  '@type': 'FAQPage',
  mainEntity: faq.map(({ q, a }) => ({ '@type': 'Question', name: q, acceptedAnswer: { '@type': 'Answer', text: a } })),
};
// Lets search engines show the demo video. Its file names are hashed, so they are read from the page.
const clip = html.match(/<video[^>]*?\ssrc="([^"]+\.mp4)"[^>]*?\sposter="([^"]+)"/);
if (!clip) throw new Error('The page has no demo video');
const demo = {
  '@context': 'https://schema.org',
  '@type': 'VideoObject',
  name: 'Lapwing demo: control your computer from your phone',
  description: 'Ask your phone for a file on your computer, approve the step, and it is done.',
  uploadDate: '2026-12-24T12:00:00+05:30',
  duration: 'PT35S',
  contentUrl: site + clip[1],
  thumbnailUrl: site + clip[2],
};
// Escape "<" so text can never close the script tag.
const ld = (data) => `<script type="application/ld+json">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>`;
let head = `    ${ld(app)}\n    ${ld(faqPage)}\n${site && `    ${ld(website)}\n    ${ld(demo)}\n`}`;

if (site) {
  head += `    <link rel="canonical" href="${site}/" />\n    <meta property="og:url" content="${site}/" />\n`;
  html = html.replace('content="./og.png"', `content="${site}/og.png"`);
}
html = html.replace('</head>', `${head}  </head>`);
await writeFile(`${dist}index.html`, html);

await writeFile(`${dist}robots.txt`, `User-agent: *\nAllow: /\n${site ? `\nSitemap: ${site}/sitemap.xml\n` : ''}`);
if (site) {
  const today = new Date().toISOString().slice(0, 10);
  // Every folder in public/ with an index.html is a page of its own.
  const pages = [''];
  for (const entry of await readdir(`${root}public`, { withFileTypes: true })) {
    if (entry.isDirectory() && existsSync(`${root}public/${entry.name}/index.html`)) pages.push(`${entry.name}/`);
  }
  const urls = pages.map((page) => `  <url><loc>${site}/${page}</loc><lastmod>${today}</lastmod></url>\n`).join('');
  await writeFile(
    `${dist}sitemap.xml`,
    `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}</urlset>\n`,
  );
}

await rm(ssr, { recursive: true, force: true });
console.log(`prerendered dist/index.html (${Math.round(html.length / 1024)} KB)${site ? ` for ${site}` : '; set SITE_URL for a sitemap and canonical link'}`);
