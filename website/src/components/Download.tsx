import styles from './Download.module.css';
import { LINKS } from '../links';

// The two halves of Lapwing: the app on each computer, and a way in (phone app or any browser).
const COMPUTER = [
  { label: 'Mac', href: LINKS.macDownload },
  { label: 'Windows', href: LINKS.windowsDownload },
];
const WAYS_IN = [
  { label: 'iPhone', href: LINKS.appStore || LINKS.iphoneGuide },
  { label: 'Android', href: LINKS.playStore },
  { label: 'Any browser', href: LINKS.webApp },
];

function Option({ label, href }: { label: string; href: string }) {
  if (!href) {
    return (
      <span className={`${styles.option} ${styles.soon}`}>
        {label}
        <em>coming soon</em>
      </span>
    );
  }
  return (
    <a className={styles.option} href={href}>
      {label}
      <span aria-hidden>→</span>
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
      </div>
      <div className={styles.steps}>
        <div className={styles.step}>
          <span className={styles.stepTitle}>On your computer</span>
          <div className={styles.options}>
            {COMPUTER.map((o) => (
              <Option key={o.label} {...o} />
            ))}
          </div>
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
