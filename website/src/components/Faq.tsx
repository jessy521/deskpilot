import styles from './Faq.module.css';
import { QUESTIONS } from '../content/faq';

export function Faq() {
  return (
    <section id="faq" className={styles.faq} aria-labelledby="faq-title" data-nav="ink" data-nav-link="FAQ">
      <div className={styles.head}>
        <h2 id="faq-title" className={`${styles.title} trim`}>
          Before you <em>ask.</em>
        </h2>
      </div>
      <div className={styles.list}>
        {QUESTIONS.map((item) => (
          <details key={item.q} className={styles.item}>
            <summary className={styles.q}>
              <span>{item.q}</span>
              <i aria-hidden />
            </summary>
            <p className={styles.a}>{item.a}</p>
          </details>
        ))}
      </div>
    </section>
  );
}
