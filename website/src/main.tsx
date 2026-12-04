import { StrictMode } from 'react'
import { createRoot, hydrateRoot } from 'react-dom/client'
import './styles/tokens.css'
import './styles/global.css'
import { Page } from './components/Page'

const root = document.getElementById('root')!
const app = (
  <StrictMode>
    <Page />
  </StrictMode>
)

// The production build ships the page pre-rendered (scripts/prerender.mjs): take over that HTML.
// In development the root is empty, so render from scratch.
if (root.hasChildNodes()) hydrateRoot(root, app)
else createRoot(root).render(app)
