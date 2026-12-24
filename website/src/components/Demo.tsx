import { useRef, useState } from 'react';
import styles from './Demo.module.css';
import { Words } from './Words';
import video from '../assets/demo.mp4';
import poster from '../assets/demo-poster.webp';
import captions from '../assets/demo.vtt?url&no-inline';

/** The 35-second demo (made in design/video). Nothing but the poster loads until someone presses play. */
export function Demo() {
  const player = useRef<HTMLVideoElement>(null);
  const [started, setStarted] = useState(false);
  return (
    <section className={styles.demo} aria-label="Demo video" data-nav="paper" data-nav-link="Product">
      <h2 className={`${styles.title} trim`} data-reveal-words aria-label="See it in 35 seconds.">
        <span aria-hidden>
          <Words text="See it in" /> <Words text="35 seconds." className={styles.accent} />
        </span>
      </h2>
      <div className={styles.frame} data-reveal>
        <video
          ref={player}
          className={styles.video}
          src={video}
          poster={poster}
          width={1920}
          height={1080}
          preload="none"
          controls
          playsInline
          aria-label="Lapwing demo: from a café, someone asks their phone for last month’s invoices, approves the step, and the zip file appears on their computer."
          onPlay={() => setStarted(true)}
        >
          <track kind="captions" src={captions} srcLang="en" label="English" />
        </video>
        {!started && (
          <button
            type="button"
            className={styles.play}
            aria-label="Play the demo video"
            onClick={() => {
              player.current?.focus({ preventScroll: true }); // the button goes away once it plays
              player.current?.play().catch(() => {}); // refused: the player's own controls are still there
            }}
          >
            <svg viewBox="0 0 24 24" aria-hidden>
              <path d="M8 5.5v13l11-6.5z" fill="currentColor" />
            </svg>
          </button>
        )}
      </div>
      <p className={styles.note} data-reveal>
        The café scene and the voice were made with AI. The app’s screens show sample data, and waiting time is left out.
      </p>
    </section>
  );
}
