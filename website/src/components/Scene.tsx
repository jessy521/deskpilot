import { forwardRef } from 'react';
import styles from './Scene.module.css';
import { LapwingMark } from './Icons';

/**
 * The hero's ink drawing, in a 4096 × 2640 box: a low sun, hills, a few lapwings, and the two ways in.
 * A browser window on the horizon shows your Home PC live (that's the desktop-to-desktop client),
 * a phone leans against it (the phone app), and the Home PC it shows sits far off on the hill.
 * The window's live screen follows `--face` (0 → 1) so the intro can flicker it on.
 */
export const Scene = forwardRef<HTMLDivElement>(function Scene(_, ref) {
  return (
    <div ref={ref} className={styles.scene} data-box>
      <svg className={styles.art} viewBox="0 0 4096 2640" aria-hidden>
        <circle cx="2850" cy="1580" r="760" fill="var(--sun)" />
        {/* a smaller sun behind the Home PC, so both ends of the link match */}
        <circle className={styles.wide} cx="800" cy="1250" r="330" fill="var(--sun)" />

        {/* far ridge */}
        <path
          d="M0 1780 C 420 1700 760 1560 1180 1600 S 1900 1760 2300 1690 S 3200 1520 3600 1600 S 4000 1700 4096 1690"
          fill="none"
          stroke="var(--ink)"
          strokeOpacity="0.28"
          strokeWidth="5"
        />
        {/* near hills, filled with paper so they sit in front of the sun */}
        <path
          d="M-20 2010 L-20 1600 C 260 1520 560 1330 860 1340 C 1160 1350 1380 1640 1700 1920 L1760 2010 Z"
          fill="var(--paper)"
          stroke="var(--ink)"
          strokeWidth="6"
          strokeLinejoin="round"
        />
        <path
          d="M3420 2010 C 3600 1860 3800 1720 4120 1700 L4120 2010 Z"
          fill="var(--paper)"
          stroke="var(--ink)"
          strokeWidth="6"
          strokeLinejoin="round"
        />
        {/* hill shading: short engraved strokes */}
        <g stroke="var(--ink)" strokeWidth="4" strokeLinecap="round" strokeOpacity="0.45">
          <path d="M700 1460 l120 -40 M640 1540 l200 -60 M600 1620 l260 -70 M1060 1520 l140 60 M1120 1620 l200 90" />
          <path d="M3760 1800 l140 -40 M3700 1880 l240 -60" />
        </g>
        {/* horizon and ground */}
        <path d="M0 2010 H4096" stroke="var(--ink)" strokeWidth="6" />
        <g stroke="var(--ink)" strokeWidth="4" strokeLinecap="round" strokeOpacity="0.35">
          <path d="M260 2110 h420 M980 2150 h300 M2100 2120 h520 M3420 2170 h360" />
          <path d="M120 2290 h600 M1100 2340 h420 M2600 2310 h700 M3500 2380 h460" />
          <path d="M400 2540 h800 M2300 2560 h900" />
        </g>
        {/* shadows under the window and the phone */}
        <ellipse cx="2850" cy="2026" rx="720" ry="30" fill="var(--ink)" fillOpacity="0.12" />

        {/* lapwings (hidden on phones, where the headline sits in this sky) */}
        <g className={styles.wide} fill="none" stroke="var(--ink)" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round">
          <path className={styles.bird} d="M1500 560 q40 -40 80 0 q40 -40 80 0" />
          <path className={styles.bird} d="M1690 470 q30 -30 60 0 q30 -30 60 0" />
          <path className={styles.bird} d="M3560 700 q36 -36 72 0 q36 -36 72 0" />
        </g>

        {/* the Home PC, far away on the hill, with its own small sun (wide screens only) */}
        <g className={styles.wide}>
        <g transform="translate(700 1120) scale(0.7)" fill="var(--paper)" stroke="var(--ink)" strokeWidth="6" strokeLinejoin="round">
          <rect x="0" y="0" width="280" height="180" rx="12" />
          <path d="M120 180 L110 236 H170 L160 180 M70 240 H210" fill="none" strokeLinecap="round" />
          <path d="M30 44 h130 M30 84 h190 M30 124 h90" fill="none" strokeWidth="5" strokeLinecap="round" />
          <text x="140" y="330" className={styles.label} textAnchor="middle" stroke="none" style={{ fontSize: 83 }}>
            Home PC
          </text>
        </g>

        </g>
      </svg>

      {/* the browser window: another computer, live */}
      <div className={styles.browser} aria-hidden>
        <div className={styles.chrome}>
          <span className={styles.dots}>
            <i />
            <i />
            <i />
          </span>
          <span className={styles.tab}>Home PC · Lapwing</span>
          <span className={styles.url}>lapwing.club/app</span>
        </div>
        <div className={styles.toolbar}>
          <span className={styles.device}>
            <LapwingMark className={styles.mark} stroke={1.4} />
            Home PC
          </span>
          <span className={styles.live}>
            <i /> live
          </span>
          <span className={styles.tools}>
            <b>Take over</b>
            <b>Files</b>
            <b>Ask</b>
          </span>
        </div>
        <div className={styles.screen}>
          <div className={styles.desktop}>
            <div className={`${styles.win} ${styles.winA}`}>
              <i />
              <i />
              <i />
            </div>
            <div className={`${styles.win} ${styles.winB}`}>
              <i />
              <i />
            </div>
            <span className={styles.ripple} />
            <svg className={styles.cursor} viewBox="0 0 12 18">
              <path d="M1 1 L1 15 L4.6 11.6 L7 17 L9.4 16 L7.1 10.8 L12 10.6 Z" fill="var(--paper)" stroke="var(--ink)" strokeWidth="1.2" />
            </svg>
          </div>
        </div>
      </div>

      {/* the phone, leaning on the window */}
      <div className={styles.phone} aria-hidden>
        <div className={styles.island} />
        <div className={styles.phoneScreen}>
          <div className={styles.phoneMini}>
            <i />
            <i />
          </div>
          <div className={styles.phoneBubble}>Zip my downloads</div>
          <div className={`${styles.phoneBubble} ${styles.phoneReply}`}>Done.</div>
        </div>
      </div>
    </div>
  );
});
