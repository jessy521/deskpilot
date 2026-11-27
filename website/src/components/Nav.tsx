import styles from './Nav.module.css';
import { AccountIcon, LapwingMark } from './Icons';

/** 'ink': dark type for paper backgrounds. 'paper': light type for ink backgrounds. */
export type NavTheme = 'ink' | 'paper';

const LINKS = ['Product', 'Features', 'Security', 'Download', 'Support'];

export function Nav({ theme, active }: { theme: NavTheme; active: string }) {
  return (
    <header className={styles.nav} data-theme={theme} data-intro="nav">
      <a href="#" className={styles.logo} aria-label="Lapwing home">
        <LapwingMark className={styles.mark} />
        <span className={`${styles.logoText} trim`}>Lapwing</span>
      </a>
      <nav className={styles.links} aria-label="Main">
        {LINKS.map((l) => (
          <a key={l} href="#" className={styles.link} data-active={l === active || undefined}>
            <span className="trim">{l}</span>
          </a>
        ))}
      </nav>
      <div className={styles.right}>
        <a href="#" className={styles.account}>
          <AccountIcon className={styles.icon} />
          <span className="trim">Account</span>
        </a>
        <a href="#" className={styles.cta}>
          <span className="trim">Download</span>
        </a>
      </div>
    </header>
  );
}
