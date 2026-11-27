import { forwardRef } from 'react';
import styles from './Scene.module.css';

/**
 * The hero's ink drawing: a low sun, a horizon, hills, a few lapwings in the sky, and three of your
 * computers far away, each with a paper plane flying to it from the phone. Drawn in a 4096 × 2640 box; the phone stands at
 * PHONE_CORNERS (lib/card.ts) and is laid over it separately.
 */
type Computer = { label: string; kind: 'laptop' | 'monitor'; x: number; y: number; s: number; path: string };

// Three computers paired to the same phone, and the flight path a message takes to each.
const COMPUTERS: Computer[] = [
  { label: 'Work laptop', kind: 'laptop', x: 3380, y: 1792, s: 1, path: 'M2420 1080 C 2900 760 3480 900 3530 1760' },
  { label: 'Studio Mac', kind: 'laptop', x: 2880, y: 1478, s: 0.62, path: 'M2400 1180 C 2620 960 2900 1060 2970 1440' },
  { label: 'Home PC', kind: 'monitor', x: 760, y: 1110, s: 0.7, path: 'M1740 1040 C 1440 720 1060 760 870 1080' },
];

function Laptop() {
  return (
    <g fill="var(--paper)" stroke="var(--ink)" strokeWidth="6" strokeLinejoin="round">
      <rect x="0" y="0" width="300" height="196" rx="14" />
      <path d="M-40 206 H340 L320 226 H-20 Z" />
      <path d="M34 48 h150 M34 88 h210 M34 128 h110" fill="none" strokeWidth="5" strokeLinecap="round" />
    </g>
  );
}

function Monitor() {
  return (
    <g fill="var(--paper)" stroke="var(--ink)" strokeWidth="6" strokeLinejoin="round">
      <rect x="0" y="0" width="280" height="180" rx="12" />
      <path d="M120 180 L110 236 H170 L160 180 M70 240 H210" fill="none" strokeLinecap="round" />
      <path d="M30 44 h130 M30 84 h190 M30 124 h90" fill="none" strokeWidth="5" strokeLinecap="round" />
    </g>
  );
}

export const Scene = forwardRef<HTMLDivElement, { id: string }>(function Scene({ id }, ref) {
  const flight = `${id}-flight`;
  return (
    <div ref={ref} className={styles.scene} data-box>
      <svg className={styles.art} viewBox="0 0 4096 2640" aria-hidden>
        <circle cx="2330" cy="1560" r="760" fill="var(--sun)" />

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
          d="M2520 2010 C 2760 1820 3000 1560 3280 1520 C 3560 1480 3860 1640 4120 1700 L4120 2010 Z"
          fill="var(--paper)"
          stroke="var(--ink)"
          strokeWidth="6"
          strokeLinejoin="round"
        />
        {/* hill shading: short engraved strokes */}
        <g stroke="var(--ink)" strokeWidth="4" strokeLinecap="round" strokeOpacity="0.45">
          <path d="M700 1460 l120 -40 M640 1540 l200 -60 M600 1620 l260 -70 M1060 1520 l140 60 M1120 1620 l200 90" />
          <path d="M3180 1600 l140 -40 M3120 1680 l240 -60 M3500 1610 l160 40 M3460 1700 l260 50" />
        </g>
        {/* horizon and ground */}
        <path d="M0 2010 H4096" stroke="var(--ink)" strokeWidth="6" />
        <g stroke="var(--ink)" strokeWidth="4" strokeLinecap="round" strokeOpacity="0.35">
          <path d="M260 2110 h420 M980 2150 h300 M2700 2120 h520 M3420 2170 h360" />
          <path d="M120 2290 h600 M1100 2340 h420 M2600 2310 h700 M3500 2380 h460" />
          <path d="M400 2540 h800 M2300 2560 h900" />
        </g>
        {/* the phone's shadow */}
        <ellipse cx="2060" cy="2030" rx="420" ry="34" fill="var(--ink)" fillOpacity="0.12" />

        {/* lapwings */}
        <g fill="none" stroke="var(--ink)" strokeWidth="6" strokeLinecap="round" strokeLinejoin="round">
          <path className={styles.bird} d="M820 560 q40 -40 80 0 q40 -40 80 0" />
          <path className={styles.bird} d="M1010 470 q30 -30 60 0 q30 -30 60 0" />
          <path className={styles.bird} d="M3060 640 q36 -36 72 0 q36 -36 72 0" />
        </g>

        {/* your computers: one phone reaches all of them */}
        {COMPUTERS.map((c) => (
          <g key={c.label} transform={`translate(${c.x} ${c.y}) scale(${c.s})`}>
            {c.kind === 'laptop' ? <Laptop /> : <Monitor />}
            <text x={c.kind === 'laptop' ? 150 : 140} y={c.kind === 'laptop' ? 300 : 330} className={styles.label} textAnchor="middle" style={{ fontSize: 58 / c.s }}>
              {c.label}
            </text>
          </g>
        ))}

        {/* a message flying from the phone to each computer */}
        {COMPUTERS.map((c, i) => (
          <g key={c.label}>
            <path
              id={`${flight}-${i}`}
              d={c.path}
              fill="none"
              stroke="var(--ink)"
              strokeWidth="5"
              strokeDasharray="14 22"
              strokeLinecap="round"
            />
            <g className={styles.plane}>
              <path d="M-40 -21 L48 0 L-40 21 L-21 0 Z" fill="var(--paper)" stroke="var(--ink)" strokeWidth="6" strokeLinejoin="round" />
              <path d="M-21 0 L48 0" stroke="var(--ink)" strokeWidth="5" />
              <animateMotion
                dur="6s"
                begin={`${-i * 2}s`}
                repeatCount="indefinite"
                rotate="auto"
                keyPoints="0;1"
                keyTimes="0;1"
                calcMode="spline"
                keySplines="0.45 0 0.55 1"
              >
                <mpath href={`#${flight}-${i}`} />
              </animateMotion>
            </g>
          </g>
        ))}
      </svg>
    </div>
  );
});
