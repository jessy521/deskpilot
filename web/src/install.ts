/**
 * "Install Lapwing" (Chrome and Edge): the browser fires beforeinstallprompt once it's installable (manifest +
 * service worker); keep it so Settings can offer an Install button. Safari: File → Add to Dock instead.
 */
interface InstallPrompt extends Event {
  prompt(): Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

let pending: InstallPrompt | null = null
let installed = false
const listeners = new Set<() => void>()
let snapshot = { available: false, installed: false }
const changed = () => {
  const standalone = typeof matchMedia !== 'undefined' && matchMedia('(display-mode: standalone)').matches
  snapshot = { available: pending !== null, installed: installed || standalone }
  listeners.forEach((l) => l())
}

export function watchInstall() {
  changed()
  addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault() // offered from Settings, not as the browser's own banner
    pending = e as InstallPrompt
    changed()
  })
  addEventListener('appinstalled', () => {
    pending = null
    installed = true
    changed()
  })
  // the page's own service worker: only in the built app (the dev server serves no sw.js)
  if (import.meta.env.PROD && 'serviceWorker' in navigator) {
    navigator.serviceWorker.register(`${import.meta.env.BASE_URL}sw.js`, { scope: import.meta.env.BASE_URL }).catch(() => {})
  }
}

export const install = {
  /** The same object until something changes (React's useSyncExternalStore needs that). */
  get: () => snapshot,
  subscribe(l: () => void) {
    listeners.add(l)
    return () => listeners.delete(l)
  },
  async prompt() {
    const p = pending
    if (!p) return
    await p.prompt()
    await p.userChoice
    pending = null
    changed()
  },
}
