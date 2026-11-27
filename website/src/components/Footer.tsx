import styles from './Footer.module.css';
import { Wordmark } from './Icons';

const COLUMNS = [
  { title: 'Product', links: ['Features', 'Security', 'Download', 'Changelog'] },
  { title: 'Help', links: ['Support', 'Setup guide', 'Windows notes', 'Status'] },
  { title: 'Legal', links: ['Privacy', 'Terms', 'Delete account'] },
];

export function Footer() {
  return (
    <footer className={styles.footer} data-nav="paper" data-nav-link="Support">
      <div className={styles.top}>
        <p className={`${styles.tagline} trim`}>
          Your computers, <em>a message away.</em>
        </p>
        <div className={styles.columns}>
          {COLUMNS.map((c) => (
            <div key={c.title} className={styles.column}>
              <span className={`${styles.colTitle} trim`}>{c.title}</span>
              {c.links.map((l) => (
                <a key={l} href="#" className={`${styles.link} trim`}>
                  {l}
                </a>
              ))}
            </div>
          ))}
        </div>
      </div>
      <div className={styles.wordmark}>
        <Wordmark />
      </div>
      <div className={styles.bottom}>
        <span className="trim">© 2026 Lapwing</span>
        <span className="trim">Made for people who leave their desk</span>
      </div>
    </footer>
  );
}
