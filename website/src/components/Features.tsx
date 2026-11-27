import { useEffect, useRef, type ReactNode } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import styles from './Features.module.css';
import { Words } from './Words';
import { AnywhereVisual, ApproveVisual, AskVisual, LiveVisual, PrivateVisual, TakeOverVisual } from './Visuals';

type Panel = { title: string; text: string; tag: string; visual: ReactNode };

const PANELS: Panel[] = [
  {
    tag: 'AI agent',
    title: 'Ask in plain words',
    text: 'Type what you need the way you would ask a friend. The agent runs commands, reads and writes files, opens apps and links, and tells you what it did.',
    visual: <AskVisual />,
  },
  {
    tag: 'Live screen',
    title: 'Watch it happen',
    text: 'Your screen streams to your phone in real time with hardware video encoding, and the computer’s sound comes along with it.',
    visual: <LiveVisual />,
  },
  {
    tag: 'Take over',
    title: 'Take the wheel',
    text: 'Go full screen and use your computer by touch. Tap, drag, scroll and type on the stream, and it happens on the real desktop.',
    visual: <TakeOverVisual />,
  },
  {
    tag: 'Approvals',
    title: 'You approve every step',
    text: 'Anything that changes your computer waits for a tap on your phone first. Every action lands in an audit log you can read later.',
    visual: <ApproveVisual />,
  },
  {
    tag: 'Security',
    title: 'Private by design',
    text: 'Pair by scanning a QR code. Chat, commands, approvals, video and touch input are end-to-end encrypted, and you confirm a safety code on the computer.',
    visual: <PrivateVisual />,
  },
  {
    tag: 'Connection',
    title: 'Works from anywhere',
    text: 'Not only on the same Wi-Fi. Lapwing reaches your computer over mobile data from another city, reconnects on its own, and catches you up on anything you missed.',
    visual: <AnywhereVisual />,
  },
];

const MORE = [
  { title: 'File transfer', text: 'Send photos and documents from your phone to your computer, or pull any file back.' },
  { title: 'Clipboard sync', text: 'Copy on one device, paste on the other. Text moves between phone and computer.' },
  { title: 'Screen vision', text: 'Lapwing looks at the screen and clicks by position when an app has no other way in.' },
  { title: 'Your tools via MCP', text: 'Plug in your own MCP servers and Lapwing can use their tools too.' },
  { title: 'All your computers', text: 'Pair one phone with every Mac and PC you own, menu bar app or Windows tray, and switch between them in a tap.' },
  { title: 'Unlock from your phone', text: 'Unlock your Windows PC from the phone with a key that never leaves it.' },
  { title: 'Media and volume', text: 'Play, pause, skip and change the volume without getting off the couch.' },
  { title: 'Pick your model', text: 'Claude by default, or free Gemini, Groq and local Ollama. Keys stay in your system keychain.' },
  { title: 'Desktop panel', text: 'One window on the computer for models, keys, paired phones, activity and MCP servers.' },
];

// Lapwing next to a typical remote desktop app. Only claims Lapwing can back today.
const COMPARE: { row: string; them: boolean | 'part'; us: boolean | 'part' }[] = [
  { row: 'Full control of the remote screen', them: true, us: true },
  { row: 'File transfer and shared clipboard', them: true, us: true },
  { row: 'Works across networks, not only on your Wi-Fi', them: true, us: true },
  { row: 'Many computers from one device', them: true, us: true },
  { row: 'Live screen with the computer’s sound', them: 'part', us: true },
  { row: 'Built for the phone first', them: 'part', us: true },
  { row: 'Does the task for you from one text', them: false, us: true },
  { row: 'Asks before every change it makes', them: false, us: true },
];

const mark = (v: boolean | 'part') => (v === true ? '✓' : v === 'part' ? '~' : '—');
const markLabel = (v: boolean | 'part') => (v === true ? 'Yes' : v === 'part' ? 'Partly' : 'No');

const STEPS = [
  { title: 'Install on your computer', text: 'Download Lapwing for macOS or Windows and pick the AI model you want to use.' },
  { title: 'Scan the QR code', text: 'Open the phone app and scan. Check the safety code matches and you are paired, encrypted.' },
  { title: 'Start talking', text: 'Ask for anything. Watch it live, approve what matters, take over when you want to.' },
];

const pad = (n: number) => String(n).padStart(2, '0');

export function Features({ ready, reduced }: { ready: boolean; reduced: boolean }) {
  const root = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!ready) return;
    const r = root.current!;
    const ctx = gsap.context(() => {
      const mm = gsap.matchMedia();

      // Blur-in for anything marked data-reveal, as it enters.
      const reveal = (els: HTMLElement[]) => {
        if (reduced) {
          gsap.to(els, { opacity: 1, duration: 0.4, ease: 'power1.out' });
          return;
        }
        gsap.fromTo(
          els,
          { opacity: 0, filter: 'blur(10px)', y: 24 },
          { opacity: 1, filter: 'blur(0px)', y: 0, duration: 0.8, ease: 'power2.out', stagger: 0.08, clearProps: 'filter,transform' },
        );
      };
      ScrollTrigger.batch(r.querySelectorAll<HTMLElement>('[data-reveal]'), {
        start: 'top 88%',
        once: true,
        onEnter: (els) => reveal(els as HTMLElement[]),
      });

      // Headlines word by word, scrubbed with the scroll.
      r.querySelectorAll<HTMLElement>('[data-words]').forEach((h) => {
        gsap.set(h, { opacity: 1 });
        const words = h.querySelectorAll('[data-word]');
        if (reduced) return;
        gsap.fromTo(
          words,
          { opacity: 0.08, filter: 'blur(8px)', yPercent: 20 },
          {
            opacity: 1,
            filter: 'blur(0px)',
            yPercent: 0,
            ease: 'none',
            stagger: 0.12,
            scrollTrigger: { trigger: h, start: 'top 90%', end: 'top 45%', scrub: 0.6 },
          },
        );
      });

      // Big step numbers drift against the scroll.
      if (!reduced) {
        r.querySelectorAll<HTMLElement>('[data-drift]').forEach((n, i) => {
          gsap.fromTo(
            n,
            { yPercent: 30 + i * 18 },
            { yPercent: -10, ease: 'none', scrollTrigger: { trigger: n, start: 'top bottom', end: 'bottom top', scrub: true } },
          );
        });
      }

      // Desktop: the panels run sideways while the section is pinned.
      mm.add('(min-width: 1024px)', () => {
        const pin = r.querySelector<HTMLElement>('[data-hpin]')!;
        const track = r.querySelector<HTMLElement>('[data-track]')!;
        const bar = r.querySelector<HTMLElement>('[data-bar]')!;
        const count = r.querySelector<HTMLElement>('[data-count]')!;
        const panels = Array.from(track.children) as HTMLElement[];
        const distance = () => track.scrollWidth - pin.clientWidth;
        const move = gsap.to(track, {
          x: () => -distance(),
          ease: 'none',
          scrollTrigger: {
            trigger: pin,
            start: 'top top',
            end: () => '+=' + distance(),
            pin: true,
            scrub: reduced ? true : 0.6,
            invalidateOnRefresh: true,
            onUpdate: (self) => {
              bar.style.transform = `scaleX(${self.progress})`;
              const i = Math.min(panels.length - 1, Math.round(self.progress * (panels.length - 1)));
              count.textContent = pad(i + 1);
            },
          },
        });
        if (reduced) return;
        panels.forEach((panel) => {
          const visual = panel.querySelector<HTMLElement>('[data-visual]')!;
          const inner = panel.querySelector<HTMLElement>('[data-visual-inner]')!;
          const text = panel.querySelectorAll<HTMLElement>('[data-ptext]');
          gsap.fromTo(
            inner,
            { xPercent: 12, scale: 0.92, rotation: 2 },
            {
              xPercent: -6,
              scale: 1,
              rotation: 0,
              ease: 'none',
              scrollTrigger: { trigger: panel, containerAnimation: move, start: 'left right', end: 'right left', scrub: true },
            },
          );
          gsap.fromTo(
            visual,
            { clipPath: 'inset(8% 0% 8% 30% round 28px)' },
            {
              clipPath: 'inset(0% 0% 0% 0% round 28px)',
              ease: 'none',
              scrollTrigger: { trigger: panel, containerAnimation: move, start: 'left right', end: 'left 35%', scrub: true },
            },
          );
          gsap.fromTo(
            text,
            { opacity: 0, filter: 'blur(10px)', x: 60 },
            {
              opacity: 1,
              filter: 'blur(0px)',
              x: 0,
              stagger: 0.1,
              ease: 'power2.out',
              scrollTrigger: { trigger: panel, containerAnimation: move, start: 'left 85%', end: 'left 35%', scrub: true },
            },
          );
        });
      });

      // Mobile: the panels stack and blur in one by one.
      mm.add('(max-width: 1023px)', () => {
        r.querySelectorAll<HTMLElement>('[data-panel]').forEach((panel) => {
          gsap.fromTo(
            panel,
            { opacity: 0, y: 40, filter: reduced ? 'blur(0px)' : 'blur(10px)' },
            {
              opacity: 1,
              y: 0,
              filter: 'blur(0px)',
              duration: 0.8,
              ease: 'power2.out',
              clearProps: 'filter,transform',
              scrollTrigger: { trigger: panel, start: 'top 85%', once: true },
            },
          );
        });
      });
    }, r);
    ScrollTrigger.refresh();
    return () => ctx.revert();
  }, [ready, reduced]);

  return (
    <section ref={root} id="features" className={styles.features} aria-label="Features" data-nav="ink" data-nav-link="Features">
      <header className={styles.intro}>
        <div className={styles.label} data-reveal>
          <span className={styles.square} />
          <span className="trim">Features</span>
        </div>
        <h2 className={`${styles.big} trim`} data-words aria-label="Everything you do at your desk, now from your phone.">
          <span className={styles.l1} aria-hidden>
            <Words text="Everything you do" />
          </span>
          <span className={styles.l2} aria-hidden>
            <Words text="at your desk, now" />
          </span>
          <span className={styles.l3} aria-hidden>
            <Words text="from your" /> <Words text="phone." className={styles.accent} />
          </span>
        </h2>
        <p className={`${styles.introText} trim`} data-reveal>
          One phone, all your Macs and PCs, and an AI assistant on each. Six things make it feel like you never left your
          chair.
        </p>
      </header>

      <div className={styles.hpin} data-hpin>
        <div className={styles.hhead}>
          <span className="trim">How it works for you</span>
          <span className={`${styles.counter} trim`}>
            <span data-count>01</span> / {pad(PANELS.length)}
          </span>
        </div>
        <div className={styles.track} data-track>
          {PANELS.map((p, i) => (
            <article key={p.title} className={styles.panel} data-panel>
              <div className={styles.ptext}>
                <span className={`${styles.num} trim`} data-ptext>
                  {pad(i + 1)}
                </span>
                <span className={`${styles.tag} trim`} data-ptext>
                  {p.tag}
                </span>
                <h3 className={`${styles.ptitle} trim`} data-ptext>
                  {p.title}
                </h3>
                <p className={`${styles.pbody} trim`} data-ptext>
                  {p.text}
                </p>
              </div>
              <div className={styles.visual} data-visual>
                <div className={styles.visualInner} data-visual-inner>
                  {p.visual}
                </div>
              </div>
            </article>
          ))}
        </div>
        <div className={styles.progress}>
          <span data-bar />
        </div>
      </div>

      <div className={styles.more}>
        <div className={styles.moreHead}>
          <h2 className={`${styles.mid} trim`} data-words aria-label="And everything else">
            <span aria-hidden>
              <Words text="And everything" /> <Words text="else." className={styles.accent} />
            </span>
          </h2>
          <p className={`${styles.moreText} trim`} data-reveal>
            The small things that make a remote computer feel like it is right in front of you.
          </p>
        </div>
        <ul className={styles.grid}>
          {MORE.map((m, i) => (
            <li key={m.title} className={styles.cell} data-reveal>
              <span className={`${styles.cellNum} trim`}>{pad(i + 7)}</span>
              <h3 className={`${styles.cellTitle} trim`}>{m.title}</h3>
              <p className={`${styles.cellText} trim`}>{m.text}</p>
            </li>
          ))}
        </ul>
        <p className={`${styles.soon} trim`} data-reveal>
          <span className={styles.soonPill}>Coming next</span> Wake a sleeping computer from your phone.
        </p>
      </div>

      <div className={styles.compare}>
        <div className={styles.moreHead}>
          <h2 className={`${styles.mid} trim`} data-words aria-label="Remote desktop, and then some.">
            <span aria-hidden>
              <Words text="Remote desktop," /> <Words text="and then some." className={styles.accent} />
            </span>
          </h2>
          <p className={`${styles.moreText} trim`} data-reveal>
            Everything you expect from a remote desktop app, on your phone. Then an assistant that does the work for you.
          </p>
        </div>
        <div className={styles.table} role="table" aria-label="Lapwing compared with a typical remote desktop app">
          <div className={`${styles.trow} ${styles.thead}`} role="row" data-reveal>
            <span role="columnheader" className="trim">What you get</span>
            <span role="columnheader" className="trim">Remote desktop apps</span>
            <span role="columnheader" className={`${styles.us} trim`}>Lapwing</span>
          </div>
          {COMPARE.map((c) => (
            <div key={c.row} className={styles.trow} role="row" data-reveal>
              <span role="cell" className={`${styles.trowLabel} trim`}>{c.row}</span>
              <span role="cell" className={styles.tmark} data-v={String(c.them)} aria-label={markLabel(c.them)}>
                {mark(c.them)}
              </span>
              <span role="cell" className={`${styles.tmark} ${styles.us}`} data-v={String(c.us)} aria-label={markLabel(c.us)}>
                {mark(c.us)}
              </span>
            </div>
          ))}
        </div>
      </div>

      <div className={styles.steps}>
        <h2 className={`${styles.mid} trim`} data-words aria-label="Ready in three steps">
          <span aria-hidden>
            <Words text="Ready in three" /> <Words text="steps." className={styles.accent} />
          </span>
        </h2>
        <ol className={styles.stepList}>
          {STEPS.map((s, i) => (
            <li key={s.title} className={styles.step}>
              <span className={styles.stepNum} data-drift aria-hidden>
                {i + 1}
              </span>
              <div className={styles.stepText} data-reveal>
                <h3 className={`${styles.cellTitle} trim`}>{s.title}</h3>
                <p className={`${styles.cellText} trim`}>{s.text}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
