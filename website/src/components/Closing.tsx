import { useEffect, useRef } from 'react';
import gsap from 'gsap';
import styles from './Closing.module.css';
import { Words } from './Words';
import { PhoneFace } from './PhoneFace';
import { Scene } from './Scene';
import { PLANE_H, PLANE_W, cardQuad } from '../lib/card';
import { quadToMatrix3d } from '../lib/quad';

const OPEN_SHARE = 0.55; // share of the pinned scroll spent opening the window
const PAPER_AT = 0.45; // from here the open scene is under the nav, so the nav turns ink

/** The ending: an ink page where the hero's paper scene opens like a window, phone and all. */
export function Closing({ ready, reduced }: { ready: boolean; reduced: boolean }) {
  const root = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!ready) return;
    const r = root.current!;
    const ctx = gsap.context((self) => {
      const box = r.querySelector<HTMLElement>('[data-box]')!;
      const phone = r.querySelector<HTMLElement>('[data-phone]')!.firstElementChild as HTMLElement;
      const place = () => {
        const q = cardQuad(box.offsetLeft, box.offsetTop, box.offsetWidth, box.offsetHeight);
        phone.style.transform = quadToMatrix3d(PLANE_W, PLANE_H, q);
      };
      place();
      const ro = new ResizeObserver(place);
      ro.observe(box);
      self.add(() => () => ro.disconnect());

      const frame = r.querySelector<HTMLElement>('[data-frame]')!;
      const scaler = r.querySelector<HTMLElement>('[data-scaler]')!;
      const words = r.querySelectorAll<HTMLElement>('[data-word]');
      const items = r.querySelectorAll<HTMLElement>('[data-closing]');
      let paper = false;
      // Follows the scrubbed timeline, not the raw scroll, so the nav changes when the window has opened.
      const navFollow = () => {
        const v = tl.progress() / OPEN_SHARE >= PAPER_AT;
        if (v !== paper) {
          paper = v;
          r.dataset.nav = v ? 'ink' : 'paper';
          window.dispatchEvent(new Event('lapwing:nav'));
        }
      };
      const tl = gsap.timeline({
        onUpdate: navFollow,
        scrollTrigger: {
          trigger: r,
          start: 'top top',
          end: () => '+=' + innerHeight * 1.4,
          pin: true,
          scrub: reduced ? true : 0.6,
          invalidateOnRefresh: true,
        },
      });
      gsap.set(phone, { '--face': 0 });
      if (reduced) {
        tl.fromTo(frame, { opacity: 0 }, { opacity: 1, duration: 0.5 }, 0);
        tl.set(phone, { '--face': 1 }, 0.5);
        tl.fromTo([...words, ...items], { opacity: 0 }, { opacity: 1, duration: 0.3 }, 0.6);
      } else {
        tl.fromTo(
          frame,
          { clipPath: 'inset(20% 32% 20% 32% round 24px)' },
          { clipPath: 'inset(0% 0% 0% 0% round 0px)', duration: OPEN_SHARE, ease: 'power2.inOut' },
          0,
        );
        tl.fromTo(scaler, { scale: 1.35 }, { scale: 1, duration: OPEN_SHARE, ease: 'power2.inOut' }, 0);
        tl.to(phone, { keyframes: { '--face': [0, 0.8, 0.15, 1, 0.55, 1] }, duration: 0.15, ease: 'none' }, 0.4);
        tl.fromTo(
          words,
          { opacity: 0, filter: 'blur(12px)', yPercent: 25 },
          { opacity: 1, filter: 'blur(0px)', yPercent: 0, duration: 0.2, stagger: 0.04, ease: 'power2.out' },
          0.45,
        );
        tl.fromTo(
          items,
          { opacity: 0, filter: 'blur(10px)' },
          { opacity: 1, filter: 'blur(0px)', duration: 0.2, stagger: 0.05, ease: 'power2.out' },
          0.7,
        );
      }
    }, r);
    return () => ctx.revert();
  }, [ready, reduced]);

  return (
    <section ref={root} className={styles.closing} aria-label="Download" data-nav="paper" data-nav-link="Download">
      <div className={styles.frame} data-frame>
        <div className={styles.scaler} data-scaler>
          <Scene id="closing" />
          <div data-phone>
            <PhoneFace />
          </div>
        </div>
        <div className={styles.shade} />
      </div>
      <h2 className={`${styles.headline} trim`} aria-label="Leave the laptop. Keep the computer.">
        <span aria-hidden>
          <Words text="Leave the laptop." />
        </span>
        <span aria-hidden>
          <Words text="Keep the" /> <Words text="computer." className={styles.accent} />
        </span>
      </h2>
      <div className={styles.buttons}>
        <a href="#" className={`${styles.button} ${styles.solid}`} data-closing>
          <span className="trim">Download for macOS</span>
        </a>
        <a href="#" className={`${styles.button} ${styles.outline}`} data-closing>
          <span className="trim">Download for Windows</span>
        </a>
      </div>
      <p className={`${styles.lead} trim`} data-closing>
        Free to start. Get the phone app for iPhone or Android, install Lapwing on each of your computers, and scan the code.
      </p>
    </section>
  );
}
