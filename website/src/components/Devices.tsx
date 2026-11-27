import styles from './Devices.module.css';
import { LapwingMark } from './Icons';

/**
 * A laptop showing the agent at work and a phone mirroring it, drawn in CSS.
 * Sized in container units of its box, so it scales with whatever holds it.
 */
export function Devices() {
  return (
    <div className={styles.stage} aria-hidden>
      <div className={styles.laptop}>
        <div className={styles.screen}>
          <div className={styles.bar}>
            <i />
            <i />
            <i />
            <span>Terminal — zsh</span>
          </div>
          <div className={styles.term}>
            <p>
              <b>$</b> du -sh ~/Downloads/* | sort -rh | head -5
            </p>
            <p className={styles.dim}>2.1G  Final cut v3.mov</p>
            <p className={styles.dim}>840M  Photos-Lisbon.zip</p>
            <p className={styles.dim}>512M  Xcode_16.xip</p>
            <p>
              <b>$</b> zip -r ~/Desktop/biggest.zip …
            </p>
            <p className={styles.ok}>✓ biggest.zip, 3.9 GB</p>
          </div>
          <div className={styles.live}>
            <span /> LIVE
          </div>
          <svg className={styles.pointer} viewBox="0 0 12 18" aria-hidden>
            <path d="M1 1 L1 15 L4.6 11.6 L7 17 L9.4 16 L7.1 10.8 L12 10.6 Z" fill="#151515" stroke="#fff" strokeWidth="1" />
          </svg>
        </div>
        <div className={styles.base} />
      </div>

      <div className={styles.phone}>
        <div className={styles.phoneScreen}>
          <div className={styles.phoneHead}>
            <LapwingMark className={styles.phoneMark} />
            MacBook
            <span className={styles.dot} />
          </div>
          <div className={styles.mini}>
            <div className={styles.miniBar} />
            <div className={styles.miniLines}>
              <i />
              <i />
              <i />
              <i />
            </div>
          </div>
          <div className={`${styles.bubble} ${styles.me}`}>Zip my 5 biggest downloads</div>
          <div className={`${styles.bubble} ${styles.agent}`}>Run 2 commands?</div>
          <div className={styles.approve}>
            <span>Deny</span>
            <span className={styles.allow}>Allow</span>
          </div>
          <div className={`${styles.bubble} ${styles.agent}`}>Done. biggest.zip is on your Desktop.</div>
        </div>
      </div>
    </div>
  );
}
