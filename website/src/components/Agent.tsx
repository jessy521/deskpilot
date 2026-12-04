import { useEffect, useRef, useState } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import styles from './Agent.module.css';
import { Words } from './Words';

type Mode = 'voice' | 'type';
type Step = { kind: 'done' | 'ask'; text: string; detail?: string };
type Demo = { mode: Mode; device: string; command: string; steps: Step[] };

// Two real kinds of request: one that changes your computer (so it asks first), one that doesn't.
const DEMOS: Demo[] = [
  {
    mode: 'voice',
    device: 'Work laptop',
    command: 'Find last month’s invoices, zip them, and put them on my desktop.',
    steps: [
      { kind: 'done', text: 'Looked through Documents and Downloads', detail: 'list_dir ~/Documents ~/Downloads' },
      { kind: 'done', text: 'Found 4 invoices from November', detail: 'mdfind "invoice" -onlyin ~' },
      { kind: 'ask', text: 'Create invoices-nov.zip on your desktop?' },
      { kind: 'done', text: 'Done. invoices-nov.zip, 2.1 MB', detail: 'zip -j ~/Desktop/invoices-nov.zip …' },
    ],
  },
  {
    mode: 'type',
    device: 'Home PC',
    command: 'Open Spotify, play something calm, and set the volume to 30%.',
    steps: [
      { kind: 'done', text: 'Opened Spotify', detail: 'open_app Spotify' },
      { kind: 'done', text: 'Searched “calm” and pressed play', detail: 'looked at the screen, clicked Search' },
      { kind: 'done', text: 'Volume set to 30%', detail: 'set_volume 30' },
      { kind: 'done', text: 'Nothing changed on your computer, so no approval needed' },
    ],
  },
];

const FACTS = [
  { title: 'Full control', text: 'Mouse, keyboard, apps, files and the terminal, on Mac and Windows.' },
  { title: 'You decide', text: 'Anything that changes your computer waits for your OK on the screen you’re holding.' },
  { title: 'Voice or keys', text: 'Hold to talk on the phone app, or type from the phone or any browser.' },
];

const HOLD_END = 2.6; // seconds the finished demo stays before the next one

export function Agent({ ready, reduced }: { ready: boolean; reduced: boolean }) {
  const root = useRef<HTMLElement>(null);
  const verb = useRef<HTMLSpanElement>(null);
  const [index, setIndex] = useState(0);
  const [inView, setInView] = useState(false);
  const [paused, setPaused] = useState(false);
  const demoTl = useRef<gsap.core.Timeline | null>(null);
  const pausedRef = useRef(false);
  const demo = DEMOS[index];

  // Section reveal, and whether the demo is on screen (it only plays while it is).
  useEffect(() => {
    if (!ready) return;
    const r = root.current!;
    const ctx = gsap.context(() => {
      ScrollTrigger.create({
        trigger: r.querySelector('[data-stage]'),
        start: 'top 75%',
        end: 'bottom 15%',
        onToggle: (st) => setInView(st.isActive),
      });
      const words = r.querySelectorAll('[data-head] [data-word]');
      const parts = r.querySelectorAll('[data-reveal]');
      if (reduced) {
        gsap.set([...words, ...parts], { opacity: 1 });
        return;
      }
      const trigger = { trigger: r, start: 'top 70%', toggleActions: 'play none none reverse' };
      gsap.fromTo(
        words,
        { opacity: 0, filter: 'blur(12px)', yPercent: 25 },
        { opacity: 1, filter: 'blur(0px)', yPercent: 0, duration: 0.7, stagger: 0.09, ease: 'power2.out', clearProps: 'filter,transform', scrollTrigger: trigger },
      );
      gsap.fromTo(
        parts,
        { opacity: 0, y: 12 },
        { opacity: 1, y: 0, duration: 0.6, stagger: 0.08, delay: 0.3, ease: 'power2.out', clearProps: 'transform', scrollTrigger: trigger },
      );
    }, r);
    return () => ctx.revert();
  }, [ready, reduced]);

  // The demo: the command is heard (or typed), then the steps tick through.
  useEffect(() => {
    const r = root.current!;
    const words = r.querySelectorAll<HTMLElement>('[data-cmd] [data-word]');
    const steps = r.querySelectorAll<HTMLElement>('[data-step]');
    const allow = r.querySelector<HTMLElement>('[data-allow]');
    const stage = r.querySelector<HTMLElement>('[data-stage]')!;
    if (reduced || !inView) {
      gsap.set(words, { opacity: 1 });
      gsap.set(steps, { opacity: reduced ? 1 : 0, y: 0 });
      if (reduced && allow) allow.dataset.pressed = '';
      stage.dataset.listening = 'false';
      return;
    }
    const ctx = gsap.context(() => {
      const tl = gsap.timeline({ onComplete: () => setIndex((i) => (i + 1) % DEMOS.length) });
      demoTl.current = tl;
      if (pausedRef.current) tl.pause();
      gsap.set(steps, { opacity: 0, y: 10 });
      if (allow) delete allow.dataset.pressed;
      if (demo.mode === 'voice') {
        // Live transcription: words are there but faint, and light up as they're heard.
        gsap.set(words, { opacity: 0.16 });
        tl.call(() => void (stage.dataset.listening = 'true'));
        tl.to(words, { opacity: 1, duration: 0.25, stagger: 0.2, ease: 'power1.out' }, 0.3);
        tl.call(() => void (stage.dataset.listening = 'false'));
      } else {
        gsap.set(words, { opacity: 0 });
        tl.to(words, { opacity: 1, duration: 0.05, stagger: 0.14, ease: 'none' }, 0.3);
      }
      steps.forEach((s) => {
        tl.to(s, { opacity: 1, y: 0, duration: 0.45, ease: 'power2.out' }, '+=0.45');
        if (s.dataset.step === 'ask' && allow) {
          tl.call(() => void (allow.dataset.pressed = ''), undefined, '+=1.1');
        }
      });
      tl.to({}, { duration: HOLD_END });
    }, r);
    return () => ctx.revert();
  }, [index, inView, reduced, demo.mode]);

  // The headline's first word swaps to match the demo's mode.
  useEffect(() => {
    const el = verb.current!;
    const next = demo.mode === 'voice' ? 'Say' : 'Type';
    if (el.textContent === next) return;
    const tl = gsap.timeline();
    if (reduced) {
      el.textContent = next;
      return;
    }
    tl.to(el, { opacity: 0, yPercent: -30, filter: 'blur(8px)', duration: 0.35, ease: 'power2.in' })
      .call(() => void (el.textContent = next))
      .fromTo(
        el,
        { opacity: 0, yPercent: 30, filter: 'blur(8px)' },
        { opacity: 1, yPercent: 0, filter: 'blur(0px)', duration: 0.45, ease: 'power2.out', clearProps: 'filter,transform' },
      );
    return () => {
      tl.kill();
      el.textContent = next;
      gsap.set(el, { clearProps: 'opacity,filter,transform' });
    };
  }, [demo.mode, reduced]);

  // The demo loops, so it can be paused (and picks up where it was when resumed).
  useEffect(() => {
    pausedRef.current = paused;
    demoTl.current?.paused(paused);
  }, [paused]);

  const pick = (mode: Mode) => setIndex(DEMOS.findIndex((d) => d.mode === mode));

  return (
    <section ref={root} className={styles.agent} aria-label="The assistant" data-nav="ink" data-nav-link="Product">
      <header className={styles.head}>
        <div className={styles.label} data-reveal>
          <span className={styles.dot} />
          <span className="trim">The assistant</span>
        </div>
        <h2 className={`${styles.title} trim`} data-head aria-label="Say it or type it. It does the whole job.">
          <span aria-hidden>
            {/* Follows the demo below: Say while the spoken example plays, Type during the typed one. */}
            <span ref={verb} className={styles.accent} data-word style={{ display: 'inline-block' }}>
              Say
            </span>{' '}
            <Words text="it." />
          </span>
          <span aria-hidden>
            <Words text="It does the whole job." />
          </span>
        </h2>
        <div className={styles.aside} data-reveal>
          <p className={`${styles.lead} trim`}>
            Lapwing’s assistant has full control of your computer. Tell it what you want in one sentence and it
            works through the steps, showing you each one, and asks before it changes anything.
          </p>
          <div className={styles.switch} role="group" aria-label="Example request">
            <button type="button" aria-pressed={demo.mode === 'voice'} onClick={() => pick('voice')}>
              <MicIcon /> Say it
            </button>
            <button type="button" aria-pressed={demo.mode === 'type'} onClick={() => pick('type')}>
              <KeysIcon /> Type it
            </button>
          </div>
          <button type="button" className={styles.pause} onClick={() => setPaused((p) => !p)} aria-pressed={paused}>
            {paused ? <PlayIcon /> : <PauseIcon />} {paused ? 'Play the demo' : 'Pause the demo'}
          </button>
        </div>
      </header>

      <ul className="sr-only">
        {DEMOS.map((d) => (
          <li key={d.command}>
            Example: you {d.mode === 'voice' ? 'say' : 'type'} “{d.command}” to your {d.device}. The assistant then:{' '}
            {d.steps.map((s) => s.text).join('; ')}.
          </li>
        ))}
      </ul>

      <div className={styles.stage} data-stage data-listening="false" aria-hidden>
        <div className={styles.command}>
          <div className={styles.cmdTop}>
            <span className={styles.to}>To: {demo.device}</span>
            <span className={styles.modeTag}>
              {demo.mode === 'voice' ? <MicIcon /> : <KeysIcon />}
              {demo.mode === 'voice' ? 'Spoken' : 'Typed'}
            </span>
          </div>
          <p key={`c${index}`} className={styles.sentence} data-cmd>
            <Words text={demo.command} />
            {demo.mode === 'type' ? <span className={styles.caret} /> : null}
          </p>
          <div className={styles.cmdFoot}>
            {demo.mode === 'voice' ? (
              <span className={styles.wave}>
                {Array.from({ length: 32 }, (_, i) => (
                  <i key={i} style={{ animationDelay: `${(i * 97) % 700}ms` }} />
                ))}
              </span>
            ) : (
              <span className={styles.hint}>Press Enter to send</span>
            )}
          </div>
        </div>

        <div className={styles.log}>
          <div className={styles.logTop}>
            <span className={`${styles.logTitle} trim`}>On your {demo.device}</span>
            <span className={styles.live}>
              <i /> live
            </span>
          </div>
          <ol key={`s${index}`} className={styles.steps}>
            {demo.steps.map((s) => (
              <li key={s.text} className={styles.step} data-step={s.kind}>
                <span className={styles.icon} data-kind={s.kind}>
                  {s.kind === 'ask' ? <AskIcon /> : <CheckIcon />}
                </span>
                <span className={styles.stepBody}>
                  <span className={styles.stepText}>{s.text}</span>
                  {s.detail ? <code className={styles.detail}>{s.detail}</code> : null}
                  {s.kind === 'ask' ? (
                    <span className={styles.approve}>
                      <span>Deny</span>
                      <span className={styles.allow} data-allow>
                        Allow
                      </span>
                    </span>
                  ) : null}
                </span>
              </li>
            ))}
          </ol>
        </div>
      </div>

      <ul className={styles.facts}>
        {FACTS.map((f) => (
          <li key={f.title} className={styles.fact} data-reveal>
            <span className={`${styles.factTitle} trim`}>{f.title}</span>
            <span className={`${styles.factText} trim`}>{f.text}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function MicIcon() {
  return (
    <svg className={styles.glyph} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}

function KeysIcon() {
  return (
    <svg className={styles.glyph} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden>
      <rect x="2.5" y="6" width="19" height="12" rx="2" />
      <path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10" />
    </svg>
  );
}

function PauseIcon() {
  return (
    <svg className={styles.glyph} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <rect x="7" y="5" width="3.5" height="14" rx="1" />
      <rect x="13.5" y="5" width="3.5" height="14" rx="1" />
    </svg>
  );
}

function PlayIcon() {
  return (
    <svg className={styles.glyph} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M8 5.5v13l11-6.5z" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M6 12.5l4 4 8-9" />
    </svg>
  );
}

function AskIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
      <path d="M12 7v6M12 17h.01" />
    </svg>
  );
}
