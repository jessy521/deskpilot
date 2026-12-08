// One place for how content arrives as you scroll. Kept soft on purpose: a short fade with only a
// touch of blur, starting as soon as something is a little way into the screen, and playing once.
export const REVEAL_START = 'top 85%';

const BLUR_TEXT = 4; // px, headline words
const BLUR_BLOCK = 3; // px, paragraphs, cards, images

/** Headline words, one after another. */
export const WORDS_FROM = { opacity: 0, filter: `blur(${BLUR_TEXT}px)`, yPercent: 18 };
export const WORDS_TO = {
  opacity: 1,
  filter: 'blur(0px)',
  yPercent: 0,
  duration: 0.55,
  ease: 'power2.out',
  stagger: 0.06,
  clearProps: 'filter,transform',
};

/** Paragraphs, cards, rows and images. */
export const BLOCK_FROM = { opacity: 0, y: 14, filter: `blur(${BLUR_BLOCK}px)` };
export const BLOCK_TO = {
  opacity: 1,
  y: 0,
  filter: 'blur(0px)',
  duration: 0.5,
  ease: 'power2.out',
  stagger: 0.06,
  clearProps: 'filter,transform',
};

/** A single element fading in (the hero intro uses this). */
export const blurIn = {
  from: { opacity: 0, filter: `blur(${BLUR_BLOCK}px)` },
  to: { opacity: 1, filter: 'blur(0px)', duration: 0.5, ease: 'power2.out', clearProps: 'filter' },
};
