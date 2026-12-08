import { Fragment } from 'react';

/** Splits a line into inline-block word spans (data-word) for the word-by-word reveal. */
export function Words({ text, className }: { text: string; className?: string }) {
  const words = text.split(' ');
  return (
    <>
      {words.map((w, i) => (
        <Fragment key={i}>
          <span className={className} data-word style={{ display: 'inline-block' }}>
            {w}
          </span>
          {i < words.length - 1 ? ' ' : null}
        </Fragment>
      ))}
    </>
  );
}
