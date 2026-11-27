import { useEffect, useMemo, useRef, useState } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import styles from './Page.module.css';
import { Nav, type NavTheme } from './Nav';
import { Portal, type PortalState } from './Portal';
import { Preloader } from './Preloader';
import { HeroCopy } from './HeroCopy';
import { Ready } from './Ready';
import { Features } from './Features';
import { Closing } from './Closing';
import { Footer } from './Footer';
import { segment as seg } from '../lib/quad';

gsap.registerPlugin(ScrollTrigger);
ScrollTrigger.config({ ignoreMobileResize: true });

// Loading
const FONTS = ['300 1em "Geist"', '400 1em "Geist"', '500 1em "Geist"', '400 1em "Instrument Serif"', 'italic 400 1em "Instrument Serif"'];
const COUNTER_FOLLOW = 0.4;
const NAV_LINE = 40; // px from the top: the section under this line colours the nav
const COUNTER_CAP = 0.9;

// Scroll transition (fractions of p)
const SCROLL_SCREENS = 1.5;
const SCRUB = 0.6;
const COPY_RISE = 120;
const COPY_RISE_SPAN = [0.2, 0.8] as const;
const READY_FADE = [0.79, 0.81] as const;
const NAV_DARK_AT = 0.76;
const REVEAL_AT = 0.8;
const UNREVEAL_AT = 0.74;
const REDUCED_FADE = [0.3, 0.6] as const;

// Second screen
const TILT_Y = 8;
const TILT_X = 6;

const blurIn = (blur: number) => ({
  from: { opacity: 0, filter: `blur(${blur}px)` },
  to: { opacity: 1, filter: 'blur(0px)', duration: 0.6, ease: 'power2.out', clearProps: 'filter' },
});

const WORDS_FROM = { opacity: 0, filter: 'blur(12px)', yPercent: 25 };
const WORDS_TO = {
  opacity: 1,
  filter: 'blur(0px)',
  yPercent: 0,
  duration: 0.7,
  ease: 'power2.out',
  stagger: 0.09,
  clearProps: 'filter,transform',
};

export function Page() {
  const state = useRef<PortalState>({ scale: 0, face: 0, flash: 0, p: 0 });
  const main = useRef<HTMLElement>(null);
  const counter = useRef({ v: 0 });
  const [loaded, setLoaded] = useState(false);
  const [nav, setNav] = useState<{ theme: NavTheme; active: string }>({ theme: 'ink', active: 'Product' });
  const [scrollReady, setScrollReady] = useState(false);
  const reduced = useMemo(() => matchMedia('(prefers-reduced-motion: reduce)').matches, []);

  // Links, scroll position and the scroll lock.
  useEffect(() => {
    history.scrollRestoration = 'manual';
    window.scrollTo(0, 0);
    document.documentElement.dataset.locked = '';
    const click = (e: MouseEvent) => {
      const a = (e.target as Element).closest('a');
      if (!a) return;
      const to = a.dataset.scrollTo;
      if (to) {
        e.preventDefault();
        const el = document.getElementById(to);
        if (el && !document.documentElement.hasAttribute('data-locked'))
          window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY, behavior: 'smooth' });
      } else if (a.getAttribute('href') === '#') {
        e.preventDefault();
      }
    };
    document.addEventListener('click', click);
    return () => {
      document.removeEventListener('click', click);
      delete document.documentElement.dataset.locked;
    };
  }, []);

  // Loading: the fonts (the hero is drawn in code, so there are no photos to wait for).
  useEffect(() => {
    let stale = false;
    const c = counter.current;
    const write = () => {
      const el = document.querySelector<HTMLElement>('[data-pre="count"]');
      if (el) el.textContent = String(Math.round(c.v)).padStart(2, '0');
    };
    const follow = gsap.quickTo(c, 'v', { duration: COUNTER_FOLLOW, ease: 'power1.out', onUpdate: write });
    let done = 0;
    Promise.all(
      FONTS.map((f) =>
        document.fonts
          .load(f)
          .catch((e) => console.error('Font failed to load', e))
          .finally(() => follow((++done / FONTS.length) * COUNTER_CAP * 100)),
      ),
    ).then(() => {
      if (stale) return;
      gsap.killTweensOf(c);
      setLoaded(true);
    });
    return () => {
      stale = true;
      gsap.killTweensOf(c);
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

  // Intro, the portal transition and the second screen.
  useEffect(() => {
    if (!loaded) return;
    window.scrollTo(0, 0);
    const m = main.current!;
    const s = state.current;
    const nav = document.querySelector<HTMLElement>('[data-intro="nav"]')!;
    // While the second screen shows, the pinned <main> counts as an ink section for the nav.
    let dark = false;
    const setDark = (v: boolean) => {
      if (v !== dark) {
        dark = v;
        m.dataset.nav = v ? 'paper' : 'ink';
        m.dataset.navLink = v ? 'Features' : 'Product';
        window.dispatchEvent(new Event('lapwing:nav'));
      }
    };

    const ctx = gsap.context((self) => {
      const q = <T extends Element = HTMLElement>(sel: string) => m.querySelector<T>(sel)!;
      const qa = (sel: string) => Array.from(m.querySelectorAll<HTMLElement>(sel));
      const hero = q('[data-hero]');
      const headline = q('[data-intro="headline"]');
      const readyEl = q('[data-ready="section"]');
      const items = qa('[data-ready="item"]');
      const unlock = () => {
        delete document.documentElement.dataset.locked;
        ScrollTrigger.refresh();
      };

      // M1 · intro
      const tl = gsap.timeline();
      if (reduced) {
        gsap.set(s, { scale: 1, face: 1 });
        const all = [...qa('[data-layer]'), nav, q('[data-intro="badge"]'), headline, q('[data-intro="buttons"]'), q('[data-intro="lead"]')];
        tl.fromTo(all, { opacity: 0 }, { opacity: 1, duration: 0.4, ease: 'power1.out' }, 0);
        tl.call(unlock, undefined, 0.4);
      } else {
        const c = counter.current;
        const countEl = q('[data-pre="count"]');
        tl.to(c, { v: 100, duration: 0.5, ease: 'power1.out', onUpdate: () => void (countEl.textContent = String(Math.round(c.v)).padStart(2, '0')) }, 0);
        tl.to(q('[data-pre="counter"]'), { opacity: 0, duration: 0.15, ease: 'power1.in' }, 0.5);
        tl.to(s, { scale: 1, duration: 0.85, ease: 'power2.out' }, 0.6);
        tl.to(q('[data-pre="wordmark"]'), { opacity: 0, duration: 0.4, ease: 'power1.out' }, 0.7);
        tl.to(s, { keyframes: { face: [0, 0.8, 0.15, 1, 0.55, 1] }, duration: 0.45, ease: 'none' }, 1.05);
        tl.to(s, { keyframes: { flash: [0, 1, 0] }, duration: 0.7, ease: 'power1.out' }, 1.05);
        tl.fromTo(q('[data-intro="badge"]'), blurIn(10).from, blurIn(10).to, 1.1);
        tl.fromTo(nav, blurIn(8).from, blurIn(8).to, 1.15);
        tl.set(headline, { opacity: 1 }, 1.25);
        tl.fromTo(headline.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO, 1.25);
        tl.fromTo(q('[data-intro="buttons"]'), blurIn(10).from, blurIn(10).to, 1.55);
        tl.fromTo(q('[data-intro="lead"]'), blurIn(10).from, blurIn(10).to, 1.85);
        tl.call(unlock, undefined, 2.3);
      }

      // M4 · the second screen's reveal
      const rt = gsap.timeline({ paused: true });
      const device = q('[data-ready="device"]');
      const float = q('[data-ready="float"]');
      const art = q('[data-ready="art"]');
      const first = q('[data-ready="first"]');
      const second = q('[data-ready="second"]');
      const wordmark = q('[data-ready="wordmark"]');
      if (reduced) {
        rt.to([device, first, second, wordmark, ...items], { opacity: 1, duration: 0.4, ease: 'power1.out' }, 0);
      } else {
        rt.fromTo(device, { opacity: 0 }, { opacity: 1, duration: 0.5, ease: 'power1.out' }, 0);
        rt.fromTo(
          float,
          { rotationY: -70, rotation: 18, scale: 0.75, filter: 'blur(16px) brightness(1.6)' },
          { rotationY: 0, rotation: 0, scale: 1, filter: 'blur(0px) brightness(1)', duration: 1.4, ease: 'power3.out', clearProps: 'filter' },
          0,
        );
        rt.set(first, { opacity: 1 }, 0.15);
        rt.fromTo(first.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO, 0.15);
        rt.set(second, { opacity: 1 }, 0.3);
        rt.fromTo(second.querySelectorAll('[data-word]'), WORDS_FROM, WORDS_TO, 0.3);
        rt.fromTo(wordmark, { opacity: 0 }, { opacity: 1, duration: 1, ease: 'power1.out' }, 0.4);
        [0.55, 0.65, 0.75, 0.9].forEach((t, i) => {
          if (items[i]) rt.fromTo(items[i], blurIn(10).from, blurIn(10).to, t);
        });

        // The device floats all the time and tilts towards the pointer.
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

      // M3 · through the portal
      let shown = false;
      const apply = (p: number) => {
        s.p = p;
        if (reduced) {
          const o = seg(p, REDUCED_FADE[0], REDUCED_FADE[1]);
          readyEl.style.opacity = String(o);
          readyEl.style.visibility = o > 0 ? 'visible' : 'hidden';
          if (o >= 1 && !shown) {
            shown = true;
            rt.timeScale(1).play();
          } else if (p < REDUCED_FADE[0] && shown) {
            shown = false;
            rt.timeScale(1).reverse();
          }
          setDark(o >= 1);
          return;
        }
        hero.style.transform = `translateY(calc(${-COPY_RISE * seg(p, COPY_RISE_SPAN[0], COPY_RISE_SPAN[1])} * var(--u)))`;
        const o = seg(p, READY_FADE[0], READY_FADE[1]);
        readyEl.style.opacity = String(o);
        readyEl.style.visibility = o > 0 ? 'visible' : 'hidden';
        setDark(p >= NAV_DARK_AT);
        if (p >= REVEAL_AT && !shown) {
          shown = true;
          rt.timeScale(1).play();
        } else if (p < UNREVEAL_AT && shown) {
          shown = false;
          rt.timeScale(2).reverse();
        }
      };
      const proxy = { p: 0 };
      gsap.to(proxy, {
        p: 1,
        ease: 'none',
        onUpdate: () => apply(proxy.p),
        scrollTrigger: {
          trigger: m,
          start: 'top top',
          end: () => '+=' + innerHeight * SCROLL_SCREENS,
          pin: true,
          scrub: reduced ? true : SCRUB,
          invalidateOnRefresh: true,
        },
      });
    }, m);
    setScrollReady(true);

    return () => {
      ctx.revert();
      setScrollReady(false);
    };
  }, [loaded, reduced]);

  return (
    <>
      <Nav theme={nav.theme} active={nav.active} />
      <div>
        <main ref={main} className={styles.main} data-nav="ink" data-nav-link="Product">
          <Preloader />
          <Portal state={state} reduced={reduced} />
          <HeroCopy />
          <Ready />
        </main>
      </div>
      <Features ready={scrollReady} reduced={reduced} />
      <Closing ready={scrollReady} reduced={reduced} />
      <Footer />
    </>
  );
}
