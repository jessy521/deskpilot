import styles from './Visuals.module.css';
import { LapwingMark } from './Icons';

/** Illustrations for the "from anywhere, privately" cards. Drawn in container units of the card's visual box. */

export function PrivateVisual() {
  // A deterministic pseudo-QR pattern.
  const cells = Array.from({ length: 21 * 21 }, (_, i) => {
    const x = i % 21, y = Math.floor(i / 21);
    const finder = (fx: number, fy: number) => x >= fx && x < fx + 7 && y >= fy && y < fy + 7;
    if (finder(0, 0) || finder(14, 0) || finder(0, 14)) {
      const lx = x % 14 % 7, ly = y % 14 % 7;
      return lx === 0 || lx === 6 || ly === 0 || ly === 6 || (lx >= 2 && lx <= 4 && ly >= 2 && ly <= 4);
    }
    return ((x * 7 + y * 13 + x * y) % 5) < 2;
  });
  return (
    <div className={styles.private} aria-hidden>
      <div className={styles.qr}>
        {cells.map((on, i) => (
          <i key={i} data-on={on || undefined} />
        ))}
      </div>
      <div className={styles.safety}>
        <span className={styles.safetyLabel}>Safety code</span>
        <span className={styles.code}>4821 · 9930 · 1172</span>
        <span className={styles.match}>✓ Matches your Mac</span>
      </div>
    </div>
  );
}

export function AnywhereVisual() {
  return (
    <div className={styles.anywhere} aria-hidden>
      <svg className={styles.arc} viewBox="0 0 400 160">
        <path id="lw-arc" d="M30 140 C 120 -20, 280 -20, 370 140" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="5 7" />
        <circle className={styles.packet} r="6">
          <animateMotion dur="5.2s" repeatCount="indefinite" keyPoints="0;1;0" keyTimes="0;0.5;1" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1">
            <mpath href="#lw-arc" />
          </animateMotion>
        </circle>
      </svg>
      <div className={`${styles.node} ${styles.nodePhone}`}>
        <span className={styles.nodeIcon}>▯</span>
        <b>Your phone</b>
        <em>5G, Lisbon</em>
      </div>
      <div className={`${styles.node} ${styles.nodeLaptop}`}>
        <LapwingMark className={styles.nodeMark} />
        <b>Your laptop</b>
        <em>Home Wi-Fi, Pune</em>
      </div>
      <div className={styles.toast}>Reconnected · caught up on 3 messages</div>
    </div>
  );
}

export function ComputersVisual() {
  const rows = [
    { name: 'Work laptop', os: 'Mac', state: 'online' },
    { name: 'Home PC', os: 'Windows', state: 'online' },
    { name: 'Studio Mac', os: 'Mac', state: 'asleep' },
  ];
  return (
    <div className={styles.computers} aria-hidden>
      <div className={styles.from}>
        <span className={styles.fromOn}>iPhone</span>
        <span>Android</span>
        <span>Browser</span>
      </div>
      <ul className={styles.list}>
        {rows.map((r) => (
          <li key={r.name} className={styles.item} data-state={r.state}>
            <LapwingMark className={styles.itemMark} />
            <span className={styles.itemName}>
              {r.name}
              <em>{r.os}</em>
            </span>
            {r.state === 'online' ? (
              <span className={styles.online}>
                <i /> online
              </span>
            ) : (
              <span className={styles.wake}>Wake</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
