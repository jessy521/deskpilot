import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import { ErrorBoundary } from './ErrorBoundary'
import { watchDevice } from './device'
import { watchInstall } from './install'
import { applyTheme } from './prefs'
import './styles.css'

applyTheme()
watchDevice()
watchInstall()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </StrictMode>,
)
