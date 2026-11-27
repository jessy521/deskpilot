import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/tokens.css'
import './styles/global.css'
import { Page } from './components/Page'
import { Cursor } from './components/Cursor'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Page />
    <Cursor />
  </StrictMode>,
)
