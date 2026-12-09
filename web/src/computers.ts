/**
 * The computers on this account, as the sidebar and the start page show them: the server's list (name, OS,
 * online / asleep), whether this browser is paired with each, and the last picture this browser saw. One shared
 * store, refreshed every 15 s and when the window gets focus.
 */
import { type Device, devices, renameDevice } from './api'
import { forgetComputer, pairedIds, thumb } from './store'

export interface ComputerRow {
  id: string
  name: string
  os: string
  online: boolean
  asleep: boolean
  paired: boolean
  /** blob: URL of the last picture this browser saw, if any */
  thumb?: string
}

export type Status = 'online' | 'asleep' | 'offline'
export const statusOf = (c: { online: boolean; asleep: boolean }): Status =>
  c.online ? 'online' : c.asleep ? 'asleep' : 'offline'

export const osName = (os: string) => (os === 'darwin' ? 'Mac' : os === 'windows' ? 'Windows' : os === 'linux' ? 'Linux' : os)

/** The server's list with this browser's pairings: paired ones first, then online, then by name. */
export function mergeComputers(list: Device[], paired: Iterable<string>, thumbs: Map<string, string> = new Map()): ComputerRow[] {
  const mine = new Set(paired)
  const rank = (c: ComputerRow) => (c.paired ? 0 : 2) + (c.online ? 0 : 1)
  return list
    .map((d) => ({
      id: d.id,
      name: d.name,
      os: d.os,
      online: !!d.online,
      asleep: !!d.asleep,
      paired: mine.has(d.id),
      thumb: thumbs.get(d.id),
    }))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
}

export interface ComputersState {
  rows: ComputerRow[] | null
  error: string
}

let state: ComputersState = { rows: null, error: '' }
const listeners = new Set<() => void>()
const thumbUrls = new Map<string, string>()
let timer: ReturnType<typeof setInterval> | undefined
let users = 0

function set(next: Partial<ComputersState>) {
  state = { ...state, ...next }
  listeners.forEach((l) => l())
}

async function thumbsFor(ids: string[]): Promise<Map<string, string>> {
  for (const id of ids) {
    if (thumbUrls.has(id)) continue
    const blob = await thumb(id).catch(() => undefined)
    if (blob) thumbUrls.set(id, URL.createObjectURL(blob))
  }
  return thumbUrls
}

export async function refresh() {
  try {
    const [list, ids] = await Promise.all([devices(), pairedIds().catch(() => [] as string[])])
    set({ rows: mergeComputers(list, ids, await thumbsFor(ids)), error: '' })
  } catch (e) {
    set({ error: (e as Error).message })
  }
}

/** A new picture of a computer was saved: show it. */
export function thumbChanged(id: string, blob: Blob) {
  const old = thumbUrls.get(id)
  if (old) URL.revokeObjectURL(old)
  thumbUrls.set(id, URL.createObjectURL(blob))
  if (state.rows) set({ rows: state.rows.map((r) => (r.id === id ? { ...r, thumb: thumbUrls.get(id) } : r)) })
}

export async function rename(id: string, name: string) {
  await renameDevice(id, name.trim())
  await refresh()
}

/** Forget this browser's keys (and picture) for a computer; the computer itself isn't touched. */
export async function forget(id: string) {
  await forgetComputer(id)
  const url = thumbUrls.get(id)
  if (url) URL.revokeObjectURL(url)
  thumbUrls.delete(id)
  await refresh()
}

const onFocus = () => void refresh()

export const computers = {
  get: () => state,
  subscribe(l: () => void) {
    listeners.add(l)
    if (users++ === 0) {
      void refresh()
      timer = setInterval(refresh, 15_000)
      addEventListener('focus', onFocus)
    }
    return () => {
      listeners.delete(l)
      if (--users === 0) {
        clearInterval(timer)
        removeEventListener('focus', onFocus)
      }
    }
  },
}
