import styles from './HeroCopy.module.css';
import { Words } from './Words';

export function HeroCopy() {
  return (
    <div className={styles.hero} data-hero>
      <div className={styles.column}>
        <div className={styles.badge} data-intro="badge">
          <span className={styles.square} />
          <span className={`${styles.badgeText} trim`}>End-to-end encrypted from the first message</span>
        </div>
        <h1 className={`${styles.headline} trim`} aria-label="Your computers, a message away." data-intro="headline">
          <span className={styles.line} aria-hidden>
            <Words text="Your computers," />
          </span>
          <span className={styles.line} aria-hidden>
            <Words text="a message" /> <Words text="away." className={styles.accent} />
          </span>
        </h1>
      </div>

      <div className={styles.buttons} data-intro="buttons">
        <a href="#features" className={`${styles.button} ${styles.solid}`} data-scroll-to="features">
          <span className="trim">See features</span>
        </a>
        <a href="#" className={`${styles.button} ${styles.outline}`}>
          <span className="trim">Watch demo</span>
        </a>
      </div>

      <p className={`${styles.lead} trim`} data-intro="lead">
        Remote desktop for your phone, with an AI assistant built in. Control any of your computers, or just
        text what you need done.
      </p>
    </div>
  );
}
