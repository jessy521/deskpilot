import styles from './Visuals.module.css';
import { LapwingMark } from './Icons';

/** Illustrations for the feature panels. Drawn in container units of the panel's visual box. */

export function AskVisual() {
  return (
    <div className={styles.chat} aria-hidden>
      <div className={`${styles.msg} ${styles.me}`}>Find the invoice PDFs from October and email them to me</div>
      <div className={styles.tools}>
        <span>list_dir ~/Documents</span>
        <span>run_shell mdfind</span>
        <span>open_app Mail</span>
      </div>
      <div className={`${styles.msg} ${styles.agent}`}>
        Found 4 invoices from October. I've attached them to a new email to you. Send it?
      </div>
      <div className={styles.input}>
        <span>Ask your computer anything</span>
        <i>↑</i>
      </div>
    </div>
  );
}

export function LiveVisual() {
  return (
    <div className={styles.live} aria-hidden>
      <div className={styles.liveScreen}>
        <div className={styles.liveTop}>
          <span className={styles.rec} /> LIVE
          <em>60 fps · H.264</em>
        </div>
        <div className={styles.windows}>
          <i />
          <i />
          <i />
        </div>
      </div>
      <div className={styles.eq}>
        {Array.from({ length: 28 }, (_, i) => (
          <i key={i} style={{ animationDelay: `${(i * 137) % 900}ms` }} />
        ))}
        <span>♪ Computer sound</span>
      </div>
    </div>
  );
}

export function TakeOverVisual() {
  return (
    <div className={styles.take} aria-hidden>
      <div className={styles.takeScreen}>
        <div className={styles.takeWin}>
          <div className={styles.takeBar} />
          <div className={styles.takeBody}>
            <i />
            <i />
            <i />
          </div>
        </div>
        <span className={styles.ripple} />
        <span className={`${styles.ripple} ${styles.ripple2}`} />
        <span className={styles.finger} />
      </div>
      <div className={styles.gestures}>
        <span>Tap</span>
        <span>Drag</span>
        <span>Scroll</span>
        <span>Type</span>
      </div>
    </div>
  );
}

export function ApproveVisual() {
  return (
    <div className={styles.approve} aria-hidden>
      <div className={styles.request}>
        <div className={styles.reqHead}>
          <LapwingMark className={styles.reqMark} /> Lapwing wants to run
        </div>
        <code>rm -rf ~/Downloads/old-builds</code>
        <div className={styles.reqButtons}>
          <span>Deny</span>
          <span className={styles.allow}>Allow</span>
        </div>
      </div>
      <ul className={styles.log}>
        <li>
          <b>✓</b> 14:02 read_file notes.md <em>auto</em>
        </li>
        <li>
          <b>✓</b> 14:03 run_shell git pull <em>allowed</em>
        </li>
        <li>
          <b>✕</b> 14:05 write_file .zshrc <em>denied</em>
        </li>
      </ul>
    </div>
  );
}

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
