import styles from './Faq.module.css';

// Answers are limited to what Lapwing does today (see docs/SECURITY.md and the browser client design).
const QUESTIONS = [
  {
    q: 'Is it safe to let an AI control my computer?',
    a: 'You decide what each phone and browser can reach, per folder and per app, and anything that changes your computer waits for your OK. The rules are checked in Lapwing’s own code before every action, not left to the AI, and a device that keeps hitting them is paused.',
  },
  {
    q: 'Which AI models can it use?',
    a: 'Run it on a local Ollama model, with free Gemini or Groq keys, or add your own Claude key for the most capable assistant. Your keys stay in your computer’s keychain.',
  },
  {
    q: 'Can anyone else see my screen or messages?',
    a: 'No. Chat, commands, approvals, the live screen and your touch input are end-to-end encrypted from the first message. Our server only passes along data it can’t read, and you confirm a safety code on your computer when you pair.',
  },
  {
    q: 'Which computers and phones does it work with?',
    a: 'Lapwing runs on Mac and Windows computers. You can reach them from the iPhone or Android app, or from a current version of Chrome, Edge, Firefox or Safari 17 and later. Linux computers aren’t supported yet.',
  },
  {
    q: 'Does it work when I’m away from home?',
    a: 'Yes. It works over any network, including mobile data in another city. If the connection drops, Lapwing reconnects and catches you up, and you can wake a sleeping Mac from the phone app.',
  },
  {
    q: 'Can I let someone else in for a one-off session?',
    a: 'Not yet. Guest invites are next: a link that lets someone watch, or control only the apps you pick, after you let them in at the computer.',
  },
];

export function Faq() {
  return (
    <section id="faq" className={styles.faq} aria-labelledby="faq-title" data-nav="ink" data-nav-link="FAQ">
      <div className={styles.head}>
        <span className={styles.label}>
          <span className={styles.dot} />
          Questions
        </span>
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
