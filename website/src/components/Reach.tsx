import styles from './Reach.module.css';
import { Words } from './Words';
import { AnywhereVisual, ComputersVisual, PrivateVisual } from './Visuals';

// The three things no other section covers: how many computers, from where, and how privately.
const CARDS = [
  {
    title: 'All your computers',
    text: 'One phone or one browser reaches every Mac and PC you pair. Switch between them in a tap, and wake a sleeping Mac.',
    visual: <ComputersVisual />,
  },
  {
    title: 'Any network',
    text: 'Home Wi-Fi, the office, or mobile data in another city. If the connection drops, Lapwing reconnects and catches you up.',
    visual: <AnywhereVisual />,
  },
  {
    title: 'End-to-end encrypted',
    text: 'Pair with a QR code and check the safety code on your computer. Our server only passes along data it can’t read.',
    visual: <PrivateVisual />,
  },
];

export function Reach() {
  return (
    <section className={styles.reach} aria-label="From anywhere, privately" data-nav="ink" data-nav-link="Security">
      <header className={styles.head}>
        <h2 className={`${styles.title} trim`} data-reveal-words aria-label="Reach it from anywhere. Privately.">
          <span aria-hidden>
            <Words text="Reach it from anywhere." />
          </span>
          <span aria-hidden>
            <Words text="Privately." className={styles.accent} />
          </span>
        </h2>
        <p className={`${styles.lead} trim`} data-reveal>
          Every Mac and PC you own, from the phone in your pocket or a browser on someone else’s desk, over any
          network, and only ever readable by you.
        </p>
      </header>

      <ul className={styles.cards}>
        {CARDS.map((c) => (
          <li key={c.title} className={styles.card} data-reveal>
            <div className={styles.visual}>{c.visual}</div>
            <h3 className={`${styles.cardTitle} trim`}>{c.title}</h3>
            <p className={`${styles.cardText} trim`}>{c.text}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
