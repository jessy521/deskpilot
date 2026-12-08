import styles from './WhatsNew.module.css';

// Dated from the git history. Keep it to things a user notices, newest first.
const CHANGES = [
  {
    date: 'Dec 4',
    title: 'Your computers in any browser',
    text: 'Sign in, pair with a link or your webcam, and get the live screen with sound, take-over, chat, approvals, files and clipboard. Nothing to install.',
    isNew: true,
  },
  {
    date: 'Dec 1–3',
    title: 'Access per device',
    text: 'Set folders and apps from none to write for each phone and browser, at the computer. Repeated refusals pause the device.',
  },
  {
    date: 'Nov 28',
    title: 'Wake a sleeping Mac',
    text: 'If your Mac has gone to sleep, wake it from the phone app and carry on.',
  },
  {
    date: 'Nov 27',
    title: 'Sound, files and clipboard',
    text: 'Hear the computer on the live screen, send files both ways, and copy on one device to paste on the other.',
  },
  {
    date: 'Nov 26',
    title: 'Unlock Windows from your phone',
    text: 'Unlock your PC with a key that never leaves the phone.',
  },
  {
    date: 'Nov 21',
    title: 'Talk to it',
    text: 'Hold to talk in the phone app, and watch your words appear as you speak.',
  },
];

export function WhatsNew() {
  return (
    <section className={styles.news} aria-labelledby="news-title" data-nav="paper" data-nav-link="Features">
      <div className={styles.head}>
        <h2 id="news-title" className={`${styles.title} trim`}>
          What’s <em>new.</em>
        </h2>
        <p className={styles.lead}>Lapwing is in active development. The latest changes, newest first.</p>
      </div>
      <ol className={styles.list}>
        {CHANGES.map((c) => (
          <li key={c.title} className={styles.item}>
            <span className={styles.meta}>
              <time>{c.date}</time>
              {c.isNew ? <span className={styles.newPill}>New</span> : null}
            </span>
            <span className={styles.itemTitle}>{c.title}</span>
            <span className={styles.itemText}>{c.text}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
