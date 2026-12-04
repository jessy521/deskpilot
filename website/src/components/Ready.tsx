import { forwardRef } from 'react';
import styles from './Ready.module.css';
import { PlusIcon, Wordmark } from './Icons';
import { Words } from './Words';
import { Devices } from './Devices';

export const Ready = forwardRef<HTMLElement>(function Ready(_, ref) {
  return (
    <section ref={ref} className={styles.ready} data-ready="section" aria-label="Live screen" data-nav="paper" data-nav-link="Product">
      <div className={styles.wordmark} data-ready="wordmark">
        <Wordmark className={styles.wordmarkImg} />
      </div>

      <div className={styles.device} data-ready="device">
        <div className={styles.float} data-ready="float">
          <div className={styles.art} data-ready="art">
            <Devices />
          </div>
        </div>
      </div>

      <h2 className={styles.title} aria-label="Your desk, wherever you are.">
        <span className={`${styles.head} ${styles.first} trim`} aria-hidden data-ready="first">
          <Words text="Your desk," />
        </span>
        <span className={`${styles.head} ${styles.second} trim`} aria-hidden data-ready="second">
          <Words text="wherever" /> <Words text="you are." className={styles.accent} />
        </span>
      </h2>

      <a href="#features" className={styles.more} data-ready="item" data-scroll-to="features">
        <PlusIcon className={styles.icon} />
        <span className="trim">More</span>
      </a>

      <p className={`${styles.text} trim`} data-ready="item">
        Lapwing streams your screen to your phone or any browser in real time, sound included. Tap, scroll and type on it to
        take over, or sit back and watch your assistant do the work.
      </p>

      <a href="#download" className={styles.button} data-ready="item">
        <span className="trim">Get Lapwing</span>
      </a>

      <a href="#features" className={`${styles.scroll} trim`} data-ready="item" data-scroll-to="features">
        Scroll down for more ↓
      </a>
    </section>
  );
});
