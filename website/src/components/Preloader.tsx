import styles from './Preloader.module.css';
import { Wordmark } from './Icons';

export function Preloader() {
  return (
    <div className={styles.preloader} aria-hidden>
      <div className={styles.wordmark} data-pre="wordmark">
        <Wordmark />
      </div>
      <div className={styles.counter} data-pre="counter">
        <span data-pre="count">00</span>%
      </div>
    </div>
  );
}
