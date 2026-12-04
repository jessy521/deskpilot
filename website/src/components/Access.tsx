import { useEffect, useRef, useState } from 'react';
import gsap from 'gsap';
import styles from './Access.module.css';
import { Words } from './Words';

// The levels, as Lapwing names them; each includes the ones before it.
const LEVELS = ['none', 'view', 'read', 'write'] as const;
type Level = (typeof LEVELS)[number];
const LEVEL_HINT: Record<Level, string> = {
  none: 'hidden',
  view: 'names only',
  read: 'open and search',
  write: 'create and change',
};

type Preset = 'Owner' | 'Trusted' | 'Viewer' | 'Guest';
const PRESETS: Preset[] = ['Owner', 'Trusted', 'Viewer', 'Guest'];
const PRESET_HINT: Record<Preset, string> = {
  Owner: 'Full access, shell commands included.',
  Trusted: 'Can change your files, can’t delete. No shell.',
  Viewer: 'Can look, can’t open or change anything.',
  Guest: 'Only a drop folder, so files can still be sent.',
};

// An example device's rules under each preset. Terminals stay at view or below without full access.
const ROWS: { group: 'Folders' | 'Apps'; name: string; levels: Record<Preset, Level> }[] = [
  { group: 'Folders', name: 'Home', levels: { Owner: 'write', Trusted: 'write', Viewer: 'view', Guest: 'none' } },
  { group: 'Folders', name: 'Downloads / Lapwing', levels: { Owner: 'write', Trusted: 'write', Viewer: 'view', Guest: 'write' } },
  { group: 'Apps', name: 'Spotify', levels: { Owner: 'write', Trusted: 'write', Viewer: 'view', Guest: 'none' } },
  { group: 'Apps', name: 'Mail', levels: { Owner: 'write', Trusted: 'read', Viewer: 'view', Guest: 'none' } },
  { group: 'Apps', name: 'Terminal', levels: { Owner: 'write', Trusted: 'view', Viewer: 'view', Guest: 'none' } },
];

// What happens when a device oversteps: refusals are logged, and five in ten minutes pause it.
const ATTEMPTS = [
  { time: '14:02', what: 'Open ~/Documents/Taxes', why: 'no access to this folder' },
  { time: '14:02', what: 'Run a shell command', why: 'shell is off for this device' },
  { time: '14:03', what: 'Click in Mail', why: 'Mail is view only' },
  { time: '14:03', what: 'Delete old-photos.zip', why: 'deleting isn’t allowed' },
  { time: '14:04', what: 'Open ~/Documents/Taxes', why: 'no access to this folder' },
];
const PAUSE_AFTER = 5;

const PILLARS = [
  {
    title: 'Set at the computer',
    text: 'Chosen when you pair. Tightening is instant; loosening needs Touch ID or your password, in person.',
  },
  {
    title: 'Enforced by Lapwing, not the AI',
    text: 'Every action is checked in code before it runs. Hidden apps are blacked out on the live screen.',
  },
  {
    title: 'Blocks, then pauses',
    text: 'Every refusal is logged. Five in ten minutes pause the device and stop its task.',
  },
];

export function Access({ ready, reduced }: { ready: boolean; reduced: boolean }) {
  const root = useRef<HTMLElement>(null);
  const [preset, setPreset] = useState<Preset>('Trusted');

  useEffect(() => {
    if (!ready) return;
    const r = root.current!;
    const ctx = gsap.context(() => {
      const words = r.querySelectorAll('[data-head] [data-word]');
      const parts = r.querySelectorAll('[data-reveal]');
      const attempts = r.querySelectorAll('[data-attempt]');
      const ticks = r.querySelectorAll('[data-tick]');
      const count = r.querySelector<HTMLElement>('[data-count]')!;
      const paused = r.querySelector<HTMLElement>('[data-paused]')!;
      if (reduced) {
        gsap.set([...words, ...parts, ...attempts, paused], { opacity: 1 });
        ticks.forEach((t) => t.setAttribute('data-on', ''));
        count.textContent = String(PAUSE_AFTER);
        return;
      }
      const head = { trigger: r, start: 'top 70%', toggleActions: 'play none none reverse' };
      gsap.fromTo(
        words,
        { opacity: 0, filter: 'blur(12px)', yPercent: 25 },
        { opacity: 1, filter: 'blur(0px)', yPercent: 0, duration: 0.7, stagger: 0.09, ease: 'power2.out', clearProps: 'filter,transform', scrollTrigger: head },
      );
      gsap.fromTo(
        parts,
        { opacity: 0, y: 12 },
        { opacity: 1, y: 0, duration: 0.6, stagger: 0.08, delay: 0.3, ease: 'power2.out', clearProps: 'transform', scrollTrigger: head },
      );

      // The enforcement story plays once, when the log is on screen.
      const tl = gsap.timeline({ scrollTrigger: { trigger: r.querySelector('[data-guard]'), start: 'top 70%', once: true } });
      gsap.set(attempts, { opacity: 0, y: 8 });
      gsap.set(paused, { opacity: 0, y: 10 });
      attempts.forEach((a, i) => {
        tl.to(a, { opacity: 1, y: 0, duration: 0.4, ease: 'power2.out' }, 0.3 + i * 0.7);
        tl.call(
          () => {
            ticks[i]?.setAttribute('data-on', '');
            count.textContent = String(i + 1);
          },
          undefined,
          0.5 + i * 0.7,
        );
      });
      tl.to(paused, { opacity: 1, y: 0, duration: 0.5, ease: 'power2.out' }, '+=0.5');
    }, r);
    return () => ctx.revert();
  }, [ready, reduced]);

  return (
    <section ref={root} id="access" className={styles.access} aria-label="Access control" data-nav="ink" data-nav-link="Security">
      <header className={styles.head}>
        <div className={styles.label} data-reveal>
          <span className={styles.dot} />
          <span className="trim">Access control</span>
        </div>
        <h2 className={`${styles.title} trim`} data-head aria-label="Give it the keys you choose.">
          <span aria-hidden>
            <Words text="Give it the keys" />
          </span>
          <span aria-hidden>
            <Words text="you choose." className={styles.accent} />
          </span>
        </h2>
        <p className={`${styles.lead} trim`} data-reveal>
          Full control doesn’t have to mean full access. Every phone and browser gets its own rules for which
          folders and apps it can see, open or change, and Lapwing blocks anything outside them.
        </p>
      </header>

      <div className={styles.stage}>
        {/* The permission slip: one device's rules, under each preset */}
        <div className={styles.slip} data-reveal>
          <div className={styles.slipTop}>
            <div>
              <span className={styles.kicker}>Access for</span>
              <span className={styles.device}>Sam’s iPhone</span>
            </div>
            <div className={styles.presets} role="group" aria-label="Preset">
              {PRESETS.map((p) => (
                <button key={p} type="button" aria-pressed={p === preset} onClick={() => setPreset(p)}>
                  {p}
                </button>
              ))}
            </div>
          </div>
          <p className={styles.presetHint} aria-live="polite">
            {preset}: {PRESET_HINT[preset]}
          </p>

          <div className={styles.table} role="table" aria-label={`What Sam’s iPhone can do with the ${preset} preset`}>
            <div className={`${styles.row} ${styles.scale}`} role="row">
              <span role="columnheader" className="sr-only">
                Folder or app
              </span>
              <span className={styles.ticks} role="columnheader">
                {LEVELS.map((l) => (
                  <span key={l}>
                    <b>{l}</b>
                    <em>{LEVEL_HINT[l]}</em>
                  </span>
                ))}
              </span>
            </div>
            {(['Folders', 'Apps'] as const).map((group) => (
              <div key={group} className={styles.group} role="rowgroup">
                <span className={styles.groupName} role="row">
                  <span role="rowheader">{group}</span>
                </span>
                {ROWS.filter((r) => r.group === group).map((r) => {
                  const level = r.levels[preset];
                  const step = LEVELS.indexOf(level);
                  return (
                    <div key={r.name} className={styles.row} role="row">
                      <span className={styles.name} role="rowheader">
                        {r.name}
                      </span>
                      <span className={styles.track} role="cell" aria-label={level} data-level={level}>
                        <span className={styles.fill} style={{ width: `${(step / (LEVELS.length - 1)) * 100}%` }} />
                        {LEVELS.map((l, i) => (
                          <i key={l} className={styles.stop} data-on={i <= step || undefined} />
                        ))}
                      </span>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>

          <p className={styles.slipFoot}>
            <span className={styles.stamp}>Set at the computer</span>
            Chosen when you pair. Change it any time in Lapwing → Permissions.
          </p>
        </div>

        {/* What happens when a device oversteps */}
        <div className={styles.guard} data-guard data-reveal>
          <div className={styles.guardTop}>
            <span className={`${styles.guardTitle} trim`}>When it oversteps</span>
            <span className={styles.guardDevice}>Sam’s iPhone</span>
          </div>
          <ol className={styles.attempts}>
            {ATTEMPTS.map((a, i) => (
              <li key={i} className={styles.attempt} data-attempt>
                <span className={styles.time}>{a.time}</span>
                <span className={styles.what}>{a.what}</span>
                <span className={styles.blocked}>
                  <BlockIcon /> Blocked · {a.why}
                </span>
              </li>
            ))}
          </ol>
          <div className={styles.meter}>
            <span className={styles.meterLabel}>
              Refusals in 10 minutes: <b data-count>0</b> of {PAUSE_AFTER}
            </span>
            <span className={styles.meterTicks} aria-hidden>
              {Array.from({ length: PAUSE_AFTER }, (_, i) => (
                <i key={i} data-tick />
              ))}
            </span>
          </div>
          <div className={styles.paused} data-paused>
            <b>Sam’s iPhone is paused</b>
            <span>Screen dark · task stopped · you’ve been notified on the computer</span>
          </div>
        </div>
      </div>

      <ul className={styles.pillars}>
        {PILLARS.map((p) => (
          <li key={p.title} className={styles.pillar} data-reveal>
            <span className={`${styles.pillarTitle} trim`}>{p.title}</span>
            <span className={`${styles.pillarText} trim`}>{p.text}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function BlockIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M6 18L18 6" />
    </svg>
  );
}
