/** This browser's own settings (not synced anywhere): theme and background notifications. */

export type Theme = 'system' | 'light' | 'dark'

export interface Prefs {
  theme: Theme
  notifications: boolean
}

const KEY = 'lapwing.prefs'
const DEFAULTS: Prefs = { theme: 'system', notifications: true }

function read(): Prefs {
  try {
    const raw = localStorage.getItem(KEY)
    const p = raw ? (JSON.parse(raw) as Partial<Prefs>) : {}
    return {
      theme: p.theme === 'light' || p.theme === 'dark' ? p.theme : 'system',
      notifications: p.notifications !== false,
    }
  } catch {
    return DEFAULTS
  }
}

let current = read()
const listeners = new Set<() => void>()

export const prefs = {
  get: () => current,
  subscribe(l: () => void) {
    listeners.add(l)
    return () => listeners.delete(l)
  },
  set(patch: Partial<Prefs>) {
    current = { ...current, ...patch }
    try {
      localStorage.setItem(KEY, JSON.stringify(current))
    } catch {
      /* private mode: for this tab only */
    }
    applyTheme()
    listeners.forEach((l) => l())
  },
}

/** `data-theme` on <html>: the stylesheet follows the system unless the user picked one. */
export function applyTheme(doc: Document | undefined = globalThis.document) {
  if (!doc) return
  const t = current.theme
  if (t === 'system') doc.documentElement.removeAttribute('data-theme')
  else doc.documentElement.setAttribute('data-theme', t)
}

/** For tests: forget what was read. */
export function _reload() {
  current = read()
}
