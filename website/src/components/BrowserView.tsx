import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react';
import gsap from 'gsap';
import styles from './BrowserView.module.css';
import { Words } from './Words';
import control from '../assets/browser-control.webp';
import sound from '../assets/browser-sound.webp';
import full from '../assets/browser-full.webp';
import chat from '../assets/browser-chat.webp';
import rules from '../assets/browser-rules.webp';
import music from '../assets/browser-music.webp';
import computers from '../assets/browser-computers.webp';

/** Where a toolbar button sits in the 2000 × 912 screenshot, so it can be ringed. */
type Spot = { x: number; y: number; w: number; h: number };

type View = {
  id: string;
  name: string;
  text: string;
  src: string;
  /** The Rules card is the computer's control panel, not a browser window. */
  panel?: boolean;
  alt: string;
  spot?: Spot;
  /** Where to crop on phones, where the window is taller than the screenshot. */
  focus?: string;
  /** The screenshot's size, when it isn't 2000 × 912. */
  size?: [number, number];
};

// The browser client's own toolbar, in its own words, plus the rules set on the computer.
const VIEWS: View[] = [
  {
    id: 'control',
    name: 'Take control',
    text: 'Your mouse and keyboard on the real desktop.',
    src: control,
    alt: 'The Lapwing browser client in control of a Windows laptop named vivobook: Edge is open on the laptop and “hello world” has just been typed into its address bar from the browser.',
    spot: { x: 1447, y: 9, w: 140, h: 40 },
    focus: '18% 0',
  },
  {
    id: 'sound',
    name: 'Sound on',
    text: 'Hear what it plays, right in your browser.',
    src: sound,
    alt: 'The laptop’s desktop streamed in the browser with Sound on, while a video plays on the laptop.',
    spot: { x: 1596, y: 9, w: 114, h: 40 },
    focus: '100% 0',
  },
  {
    id: 'full',
    name: 'Full screen',
    text: 'Just the desktop, edge to edge.',
    src: full,
    alt: 'The laptop’s Windows desktop filling the whole browser window, taskbar included.',
  },
  {
    id: 'chat',
    name: 'Chat',
    text: 'The assistant, right beside the screen.',
    src: chat,
    alt: 'The laptop’s desktop with the assistant’s chat beside it, answering “tell me about the connected device and OS” with the laptop’s model, Windows version and hardware.',
    spot: { x: 1856, y: 17, w: 72, h: 40 },
    focus: '100% 0',
  },
  {
    id: 'music',
    name: 'Play music',
    text: 'Ask for music: it finds some on YouTube and you hear it.',
    src: music,
    alt: 'The browser client with the assistant’s chat open. Asked to “play some music”, it found no music app on the laptop, offered a few choices, and on “Today’s top hits” opened a playlist on YouTube, now playing on the laptop. The video is blurred.',
    size: [1667, 717],
    focus: '100% 0',
  },
  {
    id: 'computers',
    name: 'Your computers',
    text: 'Every computer you pair, one click away.',
    src: computers,
    alt: 'The browser client’s sidebar listing your computers: the vivobook, online, and a MacBook Pro. Beside it, the vivobook’s live screen shows the Lapwing website open in Edge.',
    size: [2000, 992],
    focus: '0 0',
  },
  {
    id: 'rules',
    name: 'Rules',
    text: 'The computer decides what each browser may do.',
    src: rules,
    panel: true,
    size: [1570, 1110],
    alt: 'Lapwing’s control panel on the computer, showing the rules for “Edge on Windows · browser”: view only, the home folder’s file names, Spotify fully usable, every other app see-only, with Pause and Save rules buttons.',
  },
];

const N = VIEWS.length;
const RULES = N - 1;
const SOUND = 1; // the liveliest view, so the section opens on it
const STEP_MS = 4200;
const TILT_Y = 4;
const TILT_X = 3;

const pct = (n: number, of: number) => `${(n / of) * 100}%`;

/**
 * Where each card sits by its depth in the deck: 0 is the front, the rest fan out behind it,
 * alternating sides. x and y are in design pixels (scaled by --k in the CSS).
 */
const DECK = [
  { x: -40, y: 24, r: -2, s: 1, b: 1 },
  { x: 140, y: -30, r: 3, s: 0.9, b: 0.82 },
  { x: -200, y: -44, r: -6, s: 0.84, b: 0.72 },
  { x: 240, y: -58, r: 7, s: 0.78, b: 0.62 },
  { x: -280, y: -70, r: -9, s: 0.72, b: 0.54 },
  { x: 310, y: -80, r: 9, s: 0.68, b: 0.48 },
  { x: -320, y: -88, r: -11, s: 0.64, b: 0.44 },
];

/** Desktop to desktop: a deck of real screenshots, one card per toolbar action, that swap as you pick them. */
export function BrowserView({ reduced }: { reduced: boolean }) {
  const [active, setActive] = useState(SOUND);
  const [inView, setInView] = useState(false);
  const [auto, setAuto] = useState(true);
  const [steps, setSteps] = useState(0);
  const stage = useRef<HTMLDivElement>(null);
  const art = useRef<HTMLDivElement>(null);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const view = VIEWS[active];
  const playing = auto && inView && !reduced;

  const show = (i: number) => setActive(i);

  // The tour and the video only run while the window can be seen.
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { threshold: 0.35 });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // Goes through every view once, back to Sound, then stops. Any hover, focus or click stops it sooner.
  useEffect(() => {
    if (!playing) return;
    const id = window.setTimeout(() => {
      const next = (active + 1) % VIEWS.length;
      setActive(next);
      setSteps((s) => s + 1);
      if (steps + 1 >= VIEWS.length) setAuto(false);
    }, STEP_MS);
    return () => window.clearTimeout(id);
  }, [playing, active, steps]);

  // The window floats gently and leans towards the pointer, like the phones above it.
  useEffect(() => {
    const el = art.current;
    if (!el || reduced) return;
    const ctx = gsap.context((self) => {
      gsap.set(el, { transformPerspective: 1400 });
      gsap.fromTo(el, { yPercent: 0.8 }, { yPercent: -0.8, duration: 3.4, ease: 'sine.inOut', yoyo: true, repeat: -1 });
      const ry = gsap.quickTo(el, 'rotationY', { duration: 0.9, ease: 'power2.out' });
      const rx = gsap.quickTo(el, 'rotationX', { duration: 0.9, ease: 'power2.out' });
      const tilt = (e: PointerEvent) => {
        if (e.pointerType !== 'mouse') return;
        ry((e.clientX / innerWidth - 0.5) * 2 * TILT_Y);
        rx(-(e.clientY / innerHeight - 0.5) * 2 * TILT_X);
      };
      window.addEventListener('pointermove', tilt);
      self.add(() => () => window.removeEventListener('pointermove', tilt));
    });
    return () => ctx.revert();
  }, [reduced]);

  const stop = () => setAuto(false);

  const pick = (i: number) => {
    const n = (i + VIEWS.length) % VIEWS.length;
    stop();
    show(n);
    tabs.current[n]?.focus();
  };

  const onKey = (e: KeyboardEvent) => {
    const keys: Record<string, number> = { ArrowRight: active + 1, ArrowLeft: active - 1, Home: 0, End: RULES };
    if (e.key in keys) {
      e.preventDefault();
      pick(keys[e.key]);
    }
  };

  return (
    <section
      className={styles.browser}
      aria-labelledby="browser-title"
      data-nav="ink"
      data-nav-link="Product"
      style={{ '--step': `${STEP_MS}ms` } as CSSProperties}
    >
      <h2 id="browser-title" className={styles.title} aria-label="Or from any desktop.">
        <span className={`${styles.head} ${styles.first} trim`} aria-hidden="true" data-reveal-words>
          <Words text="Or from" />
        </span>
        <span className={`${styles.head} ${styles.second} trim`} aria-hidden="true" data-reveal-words>
          <Words text="any" /> <Words text="desktop." className={styles.accent} />
        </span>
      </h2>

      <p className={styles.lead} data-reveal>
        Open Lapwing in Chrome, Edge, Firefox or Safari on another computer and you get the same thing: the live screen,
        your hands on it, and the assistant beside it. Nothing to install.
      </p>

      <div
        ref={stage}
        id="bv-stage"
        role="tabpanel"
        aria-labelledby={`bv-tab-${view.id}`}
        className={styles.stage}
        data-view={view.id}
        onPointerEnter={(e) => e.pointerType === 'mouse' && stop()}
        data-reveal
      >
        <div ref={art} className={styles.art}>
          {/* Every view is its own card; the chosen one comes to the front and the rest fan out behind. */}
          {VIEWS.map((v, i) => {
            const depth = (i - active + N) % N;
            const at = DECK[depth];
            return (
              <figure
                key={v.id}
                className={`${styles.card} ${v.panel ? styles.panel : styles.window}`}
                data-depth={depth}
                aria-hidden={depth !== 0}
                style={
                  {
                    '--x': at.x,
                    '--y': at.y,
                    '--r': `${at.r}deg`,
                    '--s': at.s,
                    '--b': at.b,
                    '--ar': `${(v.size ?? [2000, 912]).join(' / ')}`,
                    zIndex: N - depth,
                  } as CSSProperties
                }
                onClick={
                  depth
                    ? () => {
                        stop();
                        show(i);
                      }
                    : undefined
                }
              >
                <img
                  src={v.src}
                  alt={depth === 0 ? v.alt : ''}
                  style={v.focus ? ({ '--focus': v.focus } as CSSProperties) : undefined}
                  width={(v.size ?? [2000, 912])[0]}
                  height={(v.size ?? [2000, 912])[1]}
                  loading="lazy"
                  decoding="async"
                />
                {v.spot ? (
                  <span
                    aria-hidden="true"
                    className={styles.spot}
                    data-on={depth === 0}
                    style={{ left: pct(v.spot.x, 2000), top: pct(v.spot.y, 912), width: pct(v.spot.w, 2000), height: pct(v.spot.h, 912) }}
                  />
                ) : null}
                {v.id === 'sound' ? <Player playing={depth === 0 && inView && !reduced} /> : null}
              </figure>
            );
          })}
        </div>
      </div>

      <div
        className={styles.tabs}
        role="tablist"
        aria-label="The browser client’s toolbar"
        onKeyDown={onKey}
        onFocus={stop}
        data-reveal
      >
        {VIEWS.map((v, i) => (
          <button
            key={v.id}
            ref={(el) => {
              tabs.current[i] = el;
            }}
            type="button"
            role="tab"
            id={`bv-tab-${v.id}`}
            aria-selected={i === active}
            aria-controls="bv-stage"
            tabIndex={i === active ? 0 : -1}
            className={styles.tab}
            onClick={() => {
              stop();
              show(i);
            }}
          >
            {v.name}
            {i === active && playing ? <span key={steps} className={styles.progress} aria-hidden="true" /> : null}
          </button>
        ))}
      </div>

      <p className={styles.caption}>{view.text}</p>
      <p className={styles.note} data-reveal>
        Real screenshots of a Windows laptop controlled from a browser on another computer. Personal details and the
        news feed are blurred, and so is the music video; the wallpaper and the sunrise video are our own illustrations.
      </p>
    </section>
  );
}

/** A video playing on the laptop, drawn over the Sound view's desktop. */
function Player({ playing }: { playing: boolean }) {
  const [t, setT] = useState(84);
  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => setT((s) => (s >= 219 ? 0 : s + 1)), 1000);
    return () => window.clearInterval(id);
  }, [playing]);
  const time = `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`;

  return (
    <div className={styles.player} data-playing={playing} aria-hidden="true">
      <div className={styles.playerBar}>
        <span>Morning flight.mp4</span>
        <span className={styles.winButtons}>
          <i />
          <i />
          <i className={styles.close} />
        </span>
      </div>
      <div className={styles.film}>
        <div className={styles.sun} />
        <svg className={`${styles.hills} ${styles.far}`} viewBox="0 0 800 100" preserveAspectRatio="none">
          <path d="M0 60 Q100 20 200 55 T400 60 Q500 20 600 55 T800 60 V100 H0Z" />
        </svg>
        <svg className={`${styles.hills} ${styles.near}`} viewBox="0 0 800 100" preserveAspectRatio="none">
          <path d="M0 70 Q100 40 200 68 T400 70 Q500 40 600 68 T800 70 V100 H0Z" />
        </svg>
        <svg className={styles.bird} viewBox="0 0 40 14">
          <path d="M2 10 Q10 1 20 9 Q30 1 38 10" />
        </svg>
        <svg className={`${styles.bird} ${styles.bird2}`} viewBox="0 0 40 14">
          <path d="M2 10 Q10 1 20 9 Q30 1 38 10" />
        </svg>
      </div>
      <div className={styles.controls}>
        <span className={styles.pause}>
          <i />
          <i />
        </span>
        <span className={styles.track}>
          <span className={styles.fill} style={{ transform: `scaleX(${t / 220})` }} />
        </span>
        <span className={styles.time}>{time} / 3:40</span>
        <span className={styles.eq}>
          <i />
          <i />
          <i />
          <i />
        </span>
      </div>
    </div>
  );
}
