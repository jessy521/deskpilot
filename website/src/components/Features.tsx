import { useEffect, useRef } from 'react';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import styles from './Features.module.css';
import { Words } from './Words';

const MORE = [
  { title: 'File transfer', text: 'Send photos and documents to your computer from your phone or browser, or pull any file back.' },
  { title: 'Clipboard sync', text: 'Copy on one device, paste on the other. Text moves both ways while you work.' },
  { title: 'Screen vision', text: 'Lapwing looks at the screen and clicks by position when an app has no other way in.' },
  { title: 'Your tools via MCP', text: 'Plug in your own MCP servers and Lapwing can use their tools too.' },
  { title: 'Unlock from your phone', text: 'Unlock your Windows PC from the phone with a key that never leaves it.' },
  { title: 'Wake from sleep', text: 'Wake a sleeping Mac from the phone app, then carry on where you left off.' },
  { title: 'Media and volume', text: 'Play, pause, skip and change the volume without getting off the couch.' },
  { title: 'Pick your model', text: 'Run it free on a local Ollama model or free Gemini and Groq keys, or add your Claude key for the most capable assistant. Keys stay in your keychain.' },
  { title: 'Desktop panel', text: 'One window on the computer for models, keys, paired phones, activity and MCP servers.' },
];

// Lapwing next to the remote desktop apps people know, checked against their public pages in December 2026.
// Each claim has to hold for the free or personal tier unless a note says otherwise.
type Mark = 'yes' | 'part' | 'no' | 'soon';
type Cell = Mark | [Mark, string];
const PRODUCTS = ['Lapwing', 'AnyDesk', 'TeamViewer', 'Chrome Remote Desktop'];
const COMPARE: { title: string; rows: { label: string; cells: Cell[] }[] }[] = [
  {
    title: 'The remote desktop basics',
    rows: [
      { label: 'See and control the screen', cells: ['yes', 'yes', 'yes', 'yes'] },
      { label: 'Phone app with touch control', cells: ['yes', 'yes', 'yes', 'yes'] },
      { label: 'Sound from the computer', cells: ['yes', 'yes', 'yes', ['part', 'Windows hosts']] },
      { label: 'Files both ways', cells: ['yes', 'yes', 'yes', 'yes'] },
      { label: 'Wake a sleeping computer', cells: [['part', 'Mac for now'], ['part', 'paid plans'], 'yes', 'no'] },
    ],
  },
  {
    title: 'What Lapwing adds',
    rows: [
      {
        label: 'Does the task from one message, typed or spoken',
        cells: ['yes', 'no', ['part', 'Tia: for IT teams, paid AI credits'], 'no'],
      },
      {
        label: 'Your choice of AI: local Ollama, free keys, or your Claude key',
        cells: ['yes', ['no', 'no assistant'], ['no', 'TeamViewer’s own AI only'], ['no', 'no assistant']],
      },
      { label: 'Asks before each change and keeps a log', cells: ['yes', ['no', 'no assistant'], ['yes', 'Tia'], ['no', 'no assistant']] },
      { label: 'Rules per folder and per app', cells: ['yes', ['part', 'whole session, paid plans'], ['part', 'whole session'], 'no'] },
      { label: 'Blacks out apps you choose on the live screen', cells: ['yes', 'no', 'no', 'no'] },
      { label: 'Pauses a device after repeated refusals', cells: ['yes', 'no', 'no', 'no'] },
    ],
  },
  {
    title: 'Where others are ahead today',
    rows: [
      { label: 'Linux computers', cells: [['no', 'macOS and Windows'], 'yes', 'yes', 'yes'] },
      { label: 'One-off sessions for someone else', cells: [['soon', 'guest invites'], 'yes', 'yes', 'yes'] },
    ],
  },
];

const WHY = [
  {
    title: 'It finishes the job',
    text: 'Remote desktop apps hand you a cursor. Lapwing also does the steps itself, by voice or text, on a local Ollama model, free API keys, or your Claude key when you want full power.',
  },
  {
    title: 'Rules down to the folder',
    text: 'Others switch permissions on or off for a whole session. Lapwing sets them per folder and per app, and checks every action in its own code.',
  },
  {
    title: 'Made for your phone',
    text: 'Speak a request, approve with a tap, take over by touch. At a desk, open the same computers from any browser.',
  },
];

const MARK: Record<Mark, { sign: string; label: string }> = {
  yes: { sign: '✓', label: 'Yes' },
  part: { sign: '~', label: 'Partly' },
  no: { sign: '—', label: 'No' },
  soon: { sign: '◔', label: 'Coming soon' },
};


export function Features({ ready, reduced }: { ready: boolean; reduced: boolean }) {
  const root = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!ready) return;
    const r = root.current!;
    const ctx = gsap.context(() => {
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
    }, r);
    ScrollTrigger.refresh();
    return () => ctx.revert();
  }, [ready, reduced]);

  return (
    <section ref={root} id="features" className={styles.features} aria-label="Features" data-nav="ink" data-nav-link="Features">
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
          {MORE.map((m) => (
            <li key={m.title} className={styles.cell} data-reveal>
              <h3 className={`${styles.cellTitle} trim`}>{m.title}</h3>
              <p className={`${styles.cellText} trim`}>{m.text}</p>
            </li>
          ))}
        </ul>
      </div>

      <div className={styles.compare}>
        <div className={styles.moreHead}>
          <h2 className={`${styles.mid} trim`} data-words aria-label="Remote desktop, and then some.">
            <span aria-hidden>
              <Words text="Remote desktop," /> <Words text="and then some." className={styles.accent} />
            </span>
          </h2>
          <p className={`${styles.moreText} trim`} data-reveal>
            Everything you expect from a remote desktop app, plus an assistant that does the work and rules that keep
            it in bounds.
          </p>
        </div>

        <ul className={styles.why}>
          {WHY.map((w) => (
            <li key={w.title} className={styles.whyItem} data-reveal>
              <span className={`${styles.whyTitle} trim`}>{w.title}</span>
              <span className={`${styles.whyText} trim`}>{w.text}</span>
            </li>
          ))}
        </ul>

        <div className={styles.table} role="table" aria-label="Lapwing compared with AnyDesk, TeamViewer and Chrome Remote Desktop">
          <div className={`${styles.trow} ${styles.thead}`} role="row">
            <span role="columnheader">
              <span className="sr-only">Feature</span>
            </span>
            {PRODUCTS.map((p, i) => (
              <span key={p} role="columnheader" className={i === 0 ? styles.us : undefined}>
                {p}
              </span>
            ))}
          </div>
          {COMPARE.map((g) => (
            <div key={g.title} role="rowgroup" className={styles.tgroup}>
              <div className={`${styles.trow} ${styles.tgroupTitle}`} role="row">
                <span role="rowheader">{g.title}</span>
                {PRODUCTS.map((p, i) => (
                  <span key={p} className={i === 0 ? styles.us : undefined} aria-hidden />
                ))}
              </div>
              {g.rows.map((row) => (
                <div key={row.label} className={styles.trow} role="row" data-reveal>
                  <span role="rowheader" className={styles.trowLabel}>
                    {row.label}
                  </span>
                  {row.cells.map((c, i) => {
                    const [m, note] = Array.isArray(c) ? c : [c, ''];
                    return (
                      <span
                        key={i}
                        role="cell"
                        className={`${styles.tcell} ${i === 0 ? styles.us : ''}`}
                        data-v={m}
                        data-name={PRODUCTS[i]}
                      >
                        <b aria-hidden>{MARK[m].sign}</b>
                        <span className="sr-only">{MARK[m].label}</span>
                        {note ? <em>{note}</em> : null}
                      </span>
                    );
                  })}
                </div>
              ))}
            </div>
          ))}
        </div>
        <p className={styles.sources}>
          Checked against each product’s public pages, December 2026, free or personal plans unless noted. Features
          change, so see{' '}
          <a href="https://anydesk.com/en/features" target="_blank" rel="noreferrer">
            AnyDesk
          </a>
          ,{' '}
          <a href="https://www.teamviewer.com/en/products/add-ons/ai/" target="_blank" rel="noreferrer">
            TeamViewer AI
          </a>{' '}
          and{' '}
          <a href="https://remotedesktop.google.com/" target="_blank" rel="noreferrer">
            Chrome Remote Desktop
          </a>{' '}
          for the latest.
        </p>
      </div>

    </section>
  );
}
