import { forwardRef } from 'react';
import styles from './PhoneFace.module.css';
import { LapwingMark } from './Icons';

/**
 * The phone, drawn in ink on paper: a 652 × 1024 plane (card pixels) that its owner maps onto
 * the scene with a matrix3d. The body is always drawn; the screen's contents follow `--face`
 * (0 → 1), which the intro flickers on.
 */
export const PhoneFace = forwardRef<HTMLDivElement>(function PhoneFace(_, ref) {
  return (
    <div ref={ref} className={styles.plane} aria-hidden>
      <div className={styles.phone}>
        <div className={styles.island} />
        <div className={styles.screen}>
          <div className={styles.status}>
            <span>9:41</span>
            <span className={styles.signal}>
              <i />
              <i />
              <i />
              <i />
            </span>
          </div>
          <div className={styles.head}>
            <LapwingMark className={styles.mark} stroke={1.3} />
            <span>Computers</span>
            <span className={styles.live}>
              <i /> 3 online
            </span>
          </div>
          <div className={styles.switcher}>
            <span className={styles.on}>Work laptop</span>
            <span>Home PC</span>
            <span>Studio</span>
          </div>
          <div className={styles.mini}>
            <i />
            <i />
            <i />
          </div>
          <div className={`${styles.bubble} ${styles.me}`}>Zip my 5 biggest downloads</div>
          <div className={`${styles.bubble} ${styles.agent}`}>Done. biggest.zip is on your Desktop.</div>
          <div className={styles.input}>
            <span>Ask your computer…</span>
            <i>↑</i>
          </div>
        </div>
        <div className={styles.home} />
      </div>
    </div>
  );
});
