import { useEffect, useMemo, useRef, useState } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import styles from './Page.module.css';
import { Nav, type NavTheme } from './Nav';
import { Scene } from './Scene';
import { HeroCopy } from './HeroCopy';
import { Ready } from './Ready';
import { Demo } from './Demo';
import { Agent } from './Agent';
import { Access } from './Access';
import { Reach } from './Reach';
import { Features } from './Features';
import { Faq } from './Faq';
import { UseCases } from './UseCases';
import { BrowserView } from './BrowserView';
import { WhatsNew } from './WhatsNew';
import { Download } from './Download';
import { Footer } from './Footer';
import { BLOCK_FROM, BLOCK_TO, REVEAL_START, WORDS_FROM, WORDS_TO, blurIn } from '../lib/reveal';

// The page is also rendered to static HTML at build time (src/entry-server.tsx), where there is no window.
const inBrowser = typeof window !== 'undefined';
if (inBrowser) {
  gsap.registerPlugin(ScrollTrigger);
  ScrollTrigger.config({ ignoreMobileResize: true });
}

// Loading
const FONTS = ['300 1em "Geist"', '400 1em "Geist"', '500 1em "Geist"', '400 1em "Instrument Serif"', 'italic 400 1em "Instrument Serif"'];
const FONT_WAIT_MS = 700; // start the intro after the fonts, or after this long, whichever comes first
const NAV_LINE = 40; // px from the top: the section under this line colours the nav

// Second screen
const TILT_Y = 8;
const TILT_X = 6;


export function Page() {
  const main = useRef<HTMLElement>(null);
  const ready = useRef<HTMLElement>(null);
  const [loaded, setLoaded] = useState(false);
  const [nav, setNav] = useState<{ theme: NavTheme; active: string }>({ theme: 'ink', active: 'Product' });
  const [scrollReady, setScrollReady] = useState(false);
  const reduced = useMemo(() => inBrowser && matchMedia('(prefers-reduced-motion: reduce)').matches, []);

  // In-page links that scroll smoothly to a section by id (data-scroll-to).
  useEffect(() => {
    const click = (e: MouseEvent) => {
      const a = (e.target as Element).closest('a');
      if (!a) return;
      const to = a.dataset.scrollTo;
      if (to) {
        e.preventDefault();
        const el = document.getElementById(to);
        if (el) el.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth' });
      }
    };
    document.addEventListener('click', click);
    return () => document.removeEventListener('click', click);
  }, [reduced]);

  // Wait briefly for the fonts so the headline doesn't reflow mid-intro; never longer than FONT_WAIT_MS.
  useEffect(() => {
    let stale = false;
    const fonts = Promise.all(FONTS.map((f) => document.fonts.load(f).catch((e) => console.error('Font failed to load', e))));
    Promise.race([fonts, new Promise((r) => setTimeout(r, FONT_WAIT_MS))]).then(() => {
      if (!stale) setLoaded(true);
    });
    return () => {
      stale = true;
    };
  }, []);

  // The nav takes its colours from the section under it (data-nav="ink" | "paper", data-nav-link).
  useEffect(() => {
    let last = '';
    let raf = 0;
    const check = () => {
      raf = 0;
      let theme: NavTheme = 'ink';
      let active = 'Product';
      document.querySelectorAll<HTMLElement>('[data-nav]').forEach((el) => {
        const r = el.getBoundingClientRect();
        if (r.top <= NAV_LINE && r.bottom > NAV_LINE && el.dataset.nav) {
          theme = el.dataset.nav as NavTheme;
          active = el.dataset.navLink ?? active;
        }
      });
      const key = theme + active;
      if (key !== last) {
        last = key;
        setNav({ theme, active });
      }
    };
    const queue = () => {
      if (!raf) raf = requestAnimationFrame(check);
    };
    window.addEventListener('scroll', queue, { passive: true });
    window.addEventListener('resize', queue);
    window.addEventListener('lapwing:nav', queue);
    queue();
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('scroll', queue);
      window.removeEventListener('resize', queue);
      window.removeEventListener('lapwing:nav', queue);
    };
  }, []);

  // Intro, then the second screen's reveal as it scrolls in. The hero itself doesn't move on scroll.
  useEffect(() => {
    if (!loaded) return;
    const m = main.current!;
    const r = ready.current!;
    const nav = document.querySelector<HTMLElement>('[data-intro="nav"]')!;

    const ctx = gsap.context((self) => {
      const q = <T extends Element = HTMLElement>(root: Element, sel: string) => root.querySelector<T>(sel)!;
      const media = q(m, '[data-layer]');
      const scene = q(m, '[data-box]');
      const headline = q(m, '[data-intro="headline"]');
      const done = () => {
        ScrollTrigger.refresh();
        window.dispatchEvent(new Event('lapwing:intro'));
      };

      // Intro: grow the scene from the centre, flicker the live screens on, then the copy. Scrolling is never blocked.
      const tl = gsap.timeline();
      if (reduced) {
        gsap.set(media, { scale: 1 });
        const all = [media, nav, q(m, '[data-intro="badge"]'), headline, q(m, '[data-intro="buttons"]'), q(m, '[data-intro="lead"]')];
        tl.fromTo(all, { opacity: 0 }, { opacity: 1, duration: 0.4, ease: 'power1.out' }, 0);
        tl.call(done, undefined, 0.4);
      } else {
        gsap.set(scene, { '--face': 0 });
        tl.fromTo(media, { scale: 0.92, opacity: 0 }, { scale: 1, opacity: 1, duration: 0.7, ease: 'power2.out' }, 0);
        tl.to(scene, { keyframes: { '--face': [0, 0.8, 0.15, 1, 0.55, 1] }, duration: 0.45, ease: 'none' }, 0.35);
        tl.fromTo(nav, blurIn.from, blurIn.to, 0.1);
        tl.fromTo(q(m, '[data-intro="badge"]'), blurIn.from, blurIn.to, 0.2);
        tl.set(headline, { opacity: 1 }, 0.3);
        tl.fromTo(headline.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO, 0.3);
        tl.fromTo(q(m, '[data-intro="buttons"]'), blurIn.from, blurIn.to, 0.6);
        tl.fromTo(q(m, '[data-intro="lead"]'), blurIn.from, blurIn.to, 0.75);
        tl.call(done, undefined, 1.4);
      }

      // The second screen comes in softly as it scrolls into view; its phones float and tilt towards the pointer.
      const device = q(r, '[data-ready="device"]');
      const float = q(r, '[data-ready="float"]');
      const art = q(r, '[data-ready="art"]');
      const first = q(r, '[data-ready="first"]');
      const second = q(r, '[data-ready="second"]');
      const wordmark = q(r, '[data-ready="wordmark"]');
      const items = Array.from(r.querySelectorAll<HTMLElement>('[data-ready="item"]'));
      const rt = gsap.timeline({ paused: true, scrollTrigger: { trigger: r, start: REVEAL_START, once: true } });
      if (reduced) {
        rt.to([device, first, second, wordmark, ...items], { opacity: 1, duration: 0.4, ease: 'power1.out' }, 0);
      } else {
        rt.fromTo(device, { opacity: 0 }, { opacity: 1, duration: 0.5, ease: 'power1.out' }, 0);
        rt.fromTo(
          float,
          { rotationY: -14, rotation: 3, scale: 0.96, filter: 'blur(4px)' },
          { rotationY: 0, rotation: 0, scale: 1, filter: 'blur(0px)', duration: 0.9, ease: 'power3.out', clearProps: 'filter' },
          0,
        );
        rt.set(first, { opacity: 1 }, 0.1);
        rt.fromTo(first.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO, 0.1);
        rt.set(second, { opacity: 1 }, 0.2);
        rt.fromTo(second.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO, 0.2);
        rt.fromTo(wordmark, { opacity: 0 }, { opacity: 1, duration: 0.8, ease: 'power1.out' }, 0.3);
        rt.fromTo(items, BLOCK_FROM, BLOCK_TO, 0.35);
      }

      // Everywhere else: blocks marked data-reveal and headlines marked data-reveal-words come in once,
      // softly, as they enter (settings in lib/reveal.ts).
      ScrollTrigger.batch('[data-reveal]', {
        start: REVEAL_START,
        once: true,
        onEnter: (els) => void (reduced ? gsap.to(els, { opacity: 1, duration: 0.3 }) : gsap.fromTo(els, BLOCK_FROM, BLOCK_TO)),
      });
      document.querySelectorAll<HTMLElement>('[data-reveal-words]').forEach((h) => {
        ScrollTrigger.create({
          trigger: h,
          start: REVEAL_START,
          once: true,
          onEnter: () => {
            gsap.set(h, { opacity: 1 });
            if (!reduced) gsap.fromTo(h.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO);
          },
        });
      });

      if (!reduced) {
        gsap.fromTo(
          art,
          { yPercent: 0.75, rotation: -0.75 },
          { yPercent: -0.75, rotation: 0.75, duration: 3.2, ease: 'sine.inOut', yoyo: true, repeat: -1 },
        );
        gsap.set(art, { transformPerspective: 1200 });
        const ry = gsap.quickTo(art, 'rotationY', { duration: 0.8, ease: 'power2.out' });
        const rx = gsap.quickTo(art, 'rotationX', { duration: 0.8, ease: 'power2.out' });
        const tilt = (e: PointerEvent) => {
          ry((e.clientX / innerWidth - 0.5) * 2 * TILT_Y);
          rx(-(e.clientY / innerHeight - 0.5) * 2 * TILT_X);
        };
        window.addEventListener('pointermove', tilt);
        self.add(() => () => window.removeEventListener('pointermove', tilt));
      }
    });
    setScrollReady(true);

    return () => {
      ctx.revert();
      setScrollReady(false);
    };
  }, [loaded, reduced]);

  return (
    <>
      <Nav theme={nav.theme} active={nav.active} />
      <main>
        <section ref={main} id="top" className={styles.main} aria-label="Lapwing" data-nav="ink" data-nav-link="Product">
          <div className={styles.media} data-layer>
            <Scene />
          </div>
          <HeroCopy />
        </section>
        {/* Each nav item covers one unbroken stretch: Product (hero, live screen, demo video, browser, assistant, use cases),
            Security (access control, from anywhere privately), Features (everything else, comparison,
            what's new), then FAQ and Download. */}
        <Ready ref={ready} />
        <Demo />
        <BrowserView reduced={reduced} />
        <Agent ready={scrollReady} reduced={reduced} />
        <UseCases />
        <Access ready={scrollReady} reduced={reduced} />
        <Reach />
        <Features />
        <WhatsNew />
        <Faq />
        <Download />
      </main>
      <Footer />
    </>
  );
}
