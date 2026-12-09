/**
 * The file browser's requests to the computer (desktop/deskpilot_agent/browse.py): fs.places, fs.list, fs.get,
 * fs.mkdir, fs.rename, fs.trash. Each carries a `req` id; the reply with that id settles it. The computer checks
 * every request against this browser's folder rules; `can` in a listing says which buttons to show.
 */

export interface Place {
  name: string
  path: string
}

export interface Entry {
  name: string
  dir: boolean
  size: number
  mtime: number
}

export interface Listing {
  path: string
  parent: string | null
  can: { read: boolean; write: boolean; delete: boolean }
  entries: Entry[]
  more: boolean
}

type Send = (type: string, payload: Record<string, unknown>) => void
type Reply = { type: string; payload: Record<string, unknown> }

export class BrowseError extends Error {}

export class BrowseClient {
  static timeoutMs = 15_000
  private pending = new Map<string, { resolve: (r: Reply) => void; timer: ReturnType<typeof setTimeout> }>()
  private next = 0
  private send: Send

  constructor(send: Send) {
    this.send = send
  }

  /** A reply from the computer (any fs.* message); true if it was one of ours. */
  handle(type: string, payload: Record<string, unknown>): boolean {
    const req = typeof payload.req === 'string' ? payload.req : ''
    const p = this.pending.get(req)
    if (!p) return false
    clearTimeout(p.timer)
    this.pending.delete(req)
    p.resolve({ type, payload })
    return true
  }

  private ask(type: string, payload: Record<string, unknown>): Promise<Record<string, unknown>> {
    const req = `${Date.now().toString(36)}-${(this.next++).toString(36)}`
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(req)
        reject(new BrowseError('The computer didn’t answer. Is it online?'))
      }, BrowseClient.timeoutMs)
      this.pending.set(req, {
        timer,
        resolve: ({ type: t, payload: p }) => {
          if (t === 'fs.result' && p.ok === false) reject(new BrowseError(String(p.error ?? 'The computer refused.')))
          else resolve(p)
        },
      })
      this.send(type, { ...payload, req })
    })
  }

  async places(): Promise<Place[]> {
    const p = await this.ask('fs.places', {})
    return Array.isArray(p.places) ? (p.places as Place[]) : []
  }

  async list(path: string): Promise<Listing> {
    const p = await this.ask('fs.list', { path })
    return {
      path: String(p.path ?? path),
      parent: typeof p.parent === 'string' ? p.parent : null,
      can: { read: false, write: false, delete: false, ...(p.can as object) },
      entries: Array.isArray(p.entries) ? (p.entries as Entry[]) : [],
      more: p.more === true,
    }
  }

  /** Download: once the computer says yes, the file arrives as an ordinary transfer (files.ts). */
  async get(path: string): Promise<void> {
    await this.ask('fs.get', { path })
  }

  async mkdir(folder: string, name: string): Promise<string> {
    return String((await this.ask('fs.mkdir', { path: folder, name })).path ?? '')
  }

  async rename(path: string, name: string): Promise<string> {
    return String((await this.ask('fs.rename', { path, name })).path ?? '')
  }

  async trash(path: string): Promise<void> {
    await this.ask('fs.trash', { path })
  }
}

// ---- helpers for the panel ----

/** The folders from the place that contains `path` down to it, for the breadcrumb. */
export function breadcrumb(path: string, places: Place[]): { name: string; path: string }[] {
  const sep = path.includes('\\') && !path.startsWith('/') ? '\\' : '/'
  const inside = (p: string) => path === p || path.startsWith(p.endsWith(sep) ? p : p + sep)
  const place = places.filter((p) => inside(p.path)).sort((a, b) => b.path.length - a.path.length)[0]
  const base = place ?? { name: path.split(sep).filter(Boolean)[0] ?? sep, path: path.split(sep)[0] + sep }
  const crumbs = [{ name: base.name, path: base.path }]
  const rest = path.slice(base.path.length).split(sep).filter(Boolean)
  let at = base.path
  for (const part of rest) {
    at = at.endsWith(sep) ? at + part : at + sep + part
    crumbs.push({ name: part, path: at })
  }
  return crumbs
}

/** A path inside `folder` (the computer gives absolute paths; this only appends a name). */
export function joinName(folder: string, name: string): string {
  const sep = folder.includes('\\') && !folder.startsWith('/') ? '\\' : '/'
  return folder.endsWith(sep) ? folder + name : folder + sep + name
}

/** "Today 14:05", "Mon 9:30", "3 Nov", "3 Nov 2024". */
export function shortDate(unixSeconds: number, now = new Date()): string {
  const d = new Date(unixSeconds * 1000)
  const time = d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  if (d.toDateString() === now.toDateString()) return `Today ${time}`
  const days = (now.getTime() - d.getTime()) / 86_400_000
  if (days > 0 && days < 6) return `${d.toLocaleDateString(undefined, { weekday: 'short' })} ${time}`
  const opts: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short' }
  if (d.getFullYear() !== now.getFullYear()) opts.year = 'numeric'
  return d.toLocaleDateString(undefined, opts)
}
