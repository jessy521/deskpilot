// Renders the page to static HTML at build time (see scripts/prerender.mjs), so search engines,
// link previews and visitors without JavaScript get the full content. The browser then hydrates it.
import { StrictMode } from 'react';
import { renderToString } from 'react-dom/server';
import { Page } from './components/Page';
import { QUESTIONS } from './content/faq';

export function render(): string {
  return renderToString(
    <StrictMode>
      <Page />
    </StrictMode>,
  );
}

export const faq = QUESTIONS;
