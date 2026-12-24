import styles from './Footer.module.css';
import { Wordmark } from './Icons';
import { LINKS } from '../links';

const COLUMNS: { title: string; links: [string, string][] }[] = [
  { title: 'Product', links: [['Features', '#features'], ['Security', '#access'], ['FAQ', '#faq'], ['Download', '#download']] },
  { title: 'Use it', links: [['Open in your browser', LINKS.webApp], ['Sign in', LINKS.webApp], ['Set up AI keys', LINKS.keysGuide]] },
  {
    title: 'Guides',
    links: [
      ['Control a laptop from your phone', LINKS.laptopGuide],
      ['AI computer control', LINKS.aiGuide],
      ['Compare remote desktops', LINKS.compareGuide],
      ['Lapwing on iPhone', LINKS.iphoneGuide],
    ],
  },
  { title: 'Legal', links: [['Privacy', LINKS.privacy], ['Delete account', LINKS.deleteAccount]] },
];

export function Footer() {
  return (
    <footer className={styles.footer} data-nav="paper" data-nav-link="Download">
      <div className={styles.top}>
        <p className={`${styles.tagline} trim`}>
          Your computers, <em>a message away.</em>
        </p>
        <div className={styles.columns}>
          {COLUMNS.map((c) => (
            <div key={c.title} className={styles.column}>
              <span className={`${styles.colTitle} trim`}>{c.title}</span>
              {c.links.map(([l, href]) => (
                <a key={l} href={href} className={`${styles.link} trim`}>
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
