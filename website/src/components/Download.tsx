import styles from './Download.module.css';
import { LINKS } from '../links';

// The two halves of Lapwing: the app on each computer, and a way in (phone app or any browser).
const COMPUTER = [
  { label: 'Mac', href: LINKS.macDownload, detail: 'Apple silicon · 238 MB', file: true },
  { label: 'Windows', href: LINKS.windowsDownload, detail: '64-bit · 254 MB', file: true },
];
const WAYS_IN = [
  { label: 'iPhone', href: LINKS.appStore || LINKS.iphoneGuide },
  { label: 'Android', href: LINKS.playStore },
  { label: 'Any browser', href: LINKS.webApp },
];

type OptionProps = { label: string; href: string; detail?: string; file?: boolean };

function Option({ label, href, detail, file }: OptionProps) {
  if (!href) {
    return (
      <span className={`${styles.option} ${styles.soon}`}>
        {label}
        <em>coming soon</em>
      </span>
    );
  }
  return (
    <a className={styles.option} href={href} download={file || undefined}>
      {label}
      {detail && <small>{detail}</small>}
      <span aria-hidden>{file ? '↓' : '→'}</span>
    </a>
  );
}

export function Download() {
  return (
    <section id="download" className={styles.download} aria-labelledby="download-title" data-nav="ink" data-nav-link="Download">
      <div className={styles.head}>
        <h2 id="download-title" className={`${styles.title} trim`}>
          Get <em>Lapwing.</em>
        </h2>
        <p className={styles.lead}>
          Install it on each computer you want to reach, then open it from your phone or any browser. Start on a local
          model or free keys, and add your Claude key whenever you like.
        </p>
        <a className={styles.guide} href={LINKS.keysGuide}>
          How to set up AI keys <span aria-hidden>→</span>
        </a>
      </div>
      <div className={styles.steps}>
        <div className={styles.step}>
          <span className={styles.stepTitle}>On your computer</span>
          <div className={styles.options}>
            {COMPUTER.map((o) => (
              <Option key={o.label} {...o} />
            ))}
          </div>
          <p className={styles.note}>
            Needs macOS 13 or later on an M1 or newer Mac, or Windows 10 or 11. The apps aren't signed by Apple or
            Microsoft yet: on a Mac, open Lapwing once from System Settings › Privacy &amp; Security › Open Anyway; on
            Windows, choose More info › Run anyway.
          </p>
        </div>
        <div className={styles.step}>
          <span className={styles.stepTitle}>Then reach it from</span>
          <div className={styles.options}>
            {WAYS_IN.map((o) => (
              <Option key={o.label} {...o} />
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
