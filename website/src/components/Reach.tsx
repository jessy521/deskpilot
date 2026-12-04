import { useEffect, useRef } from 'react';
import gsap from 'gsap';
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

export function Reach({ ready, reduced }: { ready: boolean; reduced: boolean }) {
  const root = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!ready) return;
    const r = root.current!;
    const ctx = gsap.context(() => {
      const words = r.querySelectorAll('[data-head] [data-word]');
      const parts = r.querySelectorAll('[data-reveal]');
      const cards = r.querySelectorAll('[data-card]');
      if (reduced) {
        gsap.set([...words, ...parts, ...cards], { opacity: 1 });
        return;
      }
      const head = { trigger: r, start: 'top 70%', toggleActions: 'play none none reverse' };
      gsap.fromTo(
        words,
        { opacity: 0, filter: 'blur(12px)', yPercent: 25 },
        { opacity: 1, filter: 'blur(0px)', yPercent: 0, duration: 0.7, stagger: 0.09, ease: 'power2.out', clearProps: 'filter,transform', scrollTrigger: head },
      );
      gsap.fromTo(
        parts,
        { opacity: 0, y: 12 },
        { opacity: 1, y: 0, duration: 0.6, stagger: 0.08, delay: 0.3, ease: 'power2.out', clearProps: 'transform', scrollTrigger: head },
      );
      gsap.fromTo(
        cards,
        { opacity: 0, y: 24, filter: 'blur(8px)' },
        {
          opacity: 1,
          y: 0,
          filter: 'blur(0px)',
          duration: 0.8,
          stagger: 0.12,
          ease: 'power2.out',
          clearProps: 'filter,transform',
          scrollTrigger: { trigger: r.querySelector('[data-cards]'), start: 'top 80%', toggleActions: 'play none none reverse' },
        },
      );
    }, r);
    return () => ctx.revert();
  }, [ready, reduced]);

  return (
    <section ref={root} className={styles.reach} aria-label="From anywhere, privately" data-nav="ink" data-nav-link="Security">
      <header className={styles.head}>
        <div className={styles.label} data-reveal>
          <span className={styles.dot} />
          <span className="trim">From anywhere</span>
        </div>
        <h2 className={`${styles.title} trim`} data-head aria-label="Reach it from anywhere. Privately.">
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

      <ul className={styles.cards} data-cards>
        {CARDS.map((c) => (
          <li key={c.title} className={styles.card} data-card>
            <div className={styles.visual}>{c.visual}</div>
            <h3 className={`${styles.cardTitle} trim`}>{c.title}</h3>
            <p className={`${styles.cardText} trim`}>{c.text}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
