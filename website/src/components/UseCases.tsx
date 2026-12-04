import { useRef, useState, type KeyboardEvent } from 'react';
import styles from './UseCases.module.css';

// Each story uses only what Lapwing does today; "help family" waits on guest invites and says so.
const CASES = [
  {
    id: 'errands',
    label: 'Errands from your phone',
    hint: 'Ask, and it’s done',
    scene: 'On the sofa',
    story:
      'You remember the pitch slides are on your work laptop. Hold to talk: “Zip the slides in Documents and put them on my desktop.” Lapwing finds them, asks before it creates the file, and tells you when it’s done.',
    uses: ['Voice', 'Files', 'Approvals'],
  },
  {
    id: 'desk',
    label: 'Work from another desk',
    hint: 'Any browser, nothing to install',
    scene: 'At a friend’s computer',
    story:
      'Open Lapwing in the browser, sign in, and pick up your Home PC with the full mouse and keyboard, sound included. Copy and paste moves between the two, and files go both ways.',
    uses: ['Browser', 'Take-over', 'Sound', 'Clipboard'],
  },
  {
    id: 'jobs',
    label: 'Keep an eye on long jobs',
    hint: 'Check in from anywhere',
    scene: 'Away from home',
    story:
      'You started a long export before you left. Open the live screen from your phone, or just ask “is the export finished?” and the assistant looks at the screen for you. If the Mac fell asleep, wake it first.',
    uses: ['Live screen', 'Screen vision', 'Wake from sleep'],
  },
  {
    id: 'family',
    label: 'Help family with their computer',
    hint: 'Coming with guest invites',
    scene: 'Coming soon',
    story:
      'Send a link. They let you in at their computer, a bar shows you’re there, and you see their screen or control only the apps they pick, for as long as they allow.',
    uses: ['Guest invites'],
    soon: true,
  },
];

export function UseCases() {
  const [active, setActive] = useState(0);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const c = CASES[active];

  // Arrow keys move between the choices, as in any tab list.
  const onKey = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = (active + step + CASES.length) % CASES.length;
    setActive(next);
    tabs.current[next]?.focus();
  };

  return (
    <section className={styles.uses} aria-labelledby="uses-title" data-nav="ink" data-nav-link="Product">
      <div className={styles.head}>
        <h2 id="uses-title" className={`${styles.title} trim`}>
          What will you use it <em>for?</em>
        </h2>
      </div>

      <div className={styles.body}>
        <div className={styles.tabs} role="tablist" aria-label="Use cases" aria-orientation="vertical" onKeyDown={onKey}>
          {CASES.map((u, i) => (
            <button
              key={u.id}
              ref={(el) => void (tabs.current[i] = el)}
              id={`use-${u.id}`}
              type="button"
              role="tab"
              aria-selected={i === active}
              aria-controls="use-panel"
              tabIndex={i === active ? 0 : -1}
              className={styles.tab}
              onClick={() => setActive(i)}
            >
              <span className={styles.tabLabel}>{u.label}</span>
              <span className={styles.tabHint}>{u.hint}</span>
            </button>
          ))}
        </div>

        <div id="use-panel" className={styles.panel} role="tabpanel" aria-labelledby={`use-${c.id}`} key={c.id}>
          <span className={`${styles.scene} ${c.soon ? styles.soon : ''}`}>{c.scene}</span>
          <p className={styles.story}>{c.story}</p>
          <div className={styles.usesList}>
            <span className={styles.usesLabel}>{c.soon ? 'Will use' : 'Uses'}</span>
            {c.uses.map((x) => (
              <span key={x} className={styles.chip}>
                {x}
              </span>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
