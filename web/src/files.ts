/**
 * Files to and from the computer over the encrypted control channel, the same protocol as the phone
 * (mobile/lib/features/chat/file_transfer.dart, desktop transfer.py): 128 KB chunks, each acknowledged, at
 * most WINDOW unacknowledged (and never more than HIGH_WATER waiting in the browser's socket, so chat, the screen
 * and pings still get through during a big upload); chunks lost on the way are sent again when acks stop; `done` carries the
 * SHA-256 and the receiver checks it.
 *
 * Browser → computer: saved in ~/Downloads/Lapwing there (if the rules allow). Computer → browser (asked of
 * the agent): kept in memory, then offered with a Save button (a normal browser download).
 */

export type FileState = 'waiting' | 'moving' | 'done' | 'failed'

export interface FileItem {
  id: string
  name: string
  size: number
  toComputer: boolean
  progress: number
  state: FileState
  /** to the computer: where it was saved there; from it: a blob: URL to save from */
  where?: string
  /** from the computer: the file itself, for the phone's share sheet */
  blob?: Blob
  error?: string
}

export const CHUNK = 128 * 1024
export const WINDOW = 16 // ~2 MB in flight: the relay is ~0.3 s away each way, so a small window caps the speed
export const HIGH_WATER = 512 * 1024
export const MAX_BYTES = 200 * 1024 * 1024

export function humanSize(n: number): string {
  if (n < 1024) return `${n} bytes`
  const units = ['KB', 'MB', 'GB']
  let s = n / 1024
  let u = 0
  while (s >= 1024 && u < units.length - 1) {
    s /= 1024
    u++
  }
  return `${s.toFixed(s < 10 ? 1 : 0)} ${units[u]}`
}

/** A name that's safe to save (no folders, no control or reserved characters). */
export function safeName(name: string): string {
  // oxlint-disable-next-line no-control-regex -- control characters are exactly what's removed
  const base = (name.split(/[/\\]/).pop() ?? '').replace(/[\x00-\x1f\x7f:*?"<>|]/g, '_').trim()
  const clean = base.replace(/^\.+/, '')
  return clean ? clean.slice(0, 180) : 'file'
}

const hexOf = (b: ArrayBuffer) => Array.from(new Uint8Array(b), (x) => x.toString(16).padStart(2, '0')).join('')

function b64(bytes: Uint8Array): string {
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

function unb64(s: string): Uint8Array<ArrayBuffer> {
  const bin = atob(s)
  const out = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i)
  return out
}

interface Up {
  item: FileItem
  accepted: (v: true | string) => void
  acceptedP: Promise<true | string>
  result: (r: Record<string, unknown>) => void
  resultP: Promise<Record<string, unknown>>
  resultDone: boolean
  acked: number
  wake: () => void
}

interface Down {
  item: FileItem
  parts: Uint8Array<ArrayBuffer>[]
  received: number
  nextSeq: number
  chain: Promise<void>
}

type Send = (type: string, payload: Record<string, unknown>) => void | Promise<void>

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

const timeout = <T>(p: Promise<T>, ms: number, fallback: T) =>
  Promise.race([p, new Promise<T>((r) => setTimeout(() => r(fallback), ms))])

export class FileTransfers {
  static resendAfterMs = 10_000
  static timeoutMs = 30_000
  private static readonly MAX_STALLS = 3
  private up = new Map<string, Up>()
  private down = new Map<string, Down>()
  private send: Send
  private onNew: (f: FileItem) => void
  private changed: () => void
  private queued: () => number

  /** `queued`: bytes still waiting in the socket (WebSocket.bufferedAmount), to pace big uploads. */
  constructor(send: Send, onNew: (f: FileItem) => void, changed: () => void, queued: () => number = () => 0) {
    this.send = send
    this.onNew = onNew
    this.changed = changed
    this.queued = queued
  }

  /** Stop a transfer that's still moving, either way; the computer is told and drops what it has. */
  cancel(id: string) {
    const up = this.up.get(id)
    if (up && !up.resultDone) {
      void this.send('file.cancel', { id })
      up.result({ ok: false, error: 'Cancelled.' })
      up.accepted('cancelled')
      up.wake()
      return
    }
    const d = this.down.get(id)
    if (d) {
      this.down.delete(id)
      void this.send('file.cancel', { id })
      this.fail(d.item, 'Cancelled.')
    }
  }

  private fail(item: FileItem, why: string) {
    item.state = 'failed'
    item.error = why
    this.changed()
  }

  // ---- browser → computer ----
  /** Into `dir` (the file browser's folder), else the computer's Downloads/Lapwing. */
  async sendFile(file: Blob & { name: string }, dir?: string): Promise<void> {
    const id = crypto.randomUUID().replace(/-/g, '')
    const item: FileItem = { id, name: file.name, size: file.size, toComputer: true, progress: 0, state: 'waiting' }
    this.onNew(item)
    if (file.size <= 0 || file.size > MAX_BYTES) {
      return this.fail(item, `Files up to ${humanSize(MAX_BYTES)} can be sent; this one is ${humanSize(file.size)}.`)
    }
    let accepted!: (v: true | string) => void
    let result!: (r: Record<string, unknown>) => void
    const up: Up = {
      item,
      accepted: (v) => accepted(v),
      acceptedP: new Promise((r) => (accepted = r)),
      result: (r) => {
        up.resultDone = true
        result(r)
      },
      resultP: new Promise((r) => (result = r)),
      resultDone: false,
      acked: -1,
      wake: () => {},
    }
    this.up.set(id, up)
    try {
      this.send('file.offer', dir ? { id, name: file.name, size: file.size, dir } : { id, name: file.name, size: file.size })
      const answer = await timeout(up.acceptedP, FileTransfers.timeoutMs, 'the computer didn’t answer')
      if (answer !== true) return this.fail(item, `Not sent: ${answer}`)
      item.state = 'moving'
      this.changed()
      const total = Math.ceil(file.size / CHUNK)
      let next = 0
      let stalls = 0
      while (up.acked < total - 1 && !up.resultDone) {
        const acked = new Promise<void>((r) => (up.wake = r)) // before sending, so an ack meanwhile isn't missed
        const before = up.acked
        if (next <= up.acked) next = up.acked + 1
        while (next < total && next - up.acked <= WINDOW) {
          while (this.queued() > HIGH_WATER && !up.resultDone) await sleep(25)
          if (up.resultDone) break
          const part = new Uint8Array(await file.slice(next * CHUNK, (next + 1) * CHUNK).arrayBuffer())
          await this.send('file.chunk', { id, seq: next, data: b64(part) })
          next++
        }
        await timeout(acked, FileTransfers.resendAfterMs, undefined)
        if (up.acked > before) {
          stalls = 0
          item.progress = Math.min(1, ((up.acked + 1) * CHUNK) / file.size)
          this.changed()
        } else if (!up.resultDone) {
          if (++stalls >= FileTransfers.MAX_STALLS) {
            this.send('file.cancel', { id })
            return this.fail(item, 'The computer stopped answering (connection lost?). Try again.')
          }
          next = up.acked + 1 // send the unacknowledged ones again
        }
      }
      if (!up.resultDone) {
        this.send('file.done', { id, sha256: hexOf(await crypto.subtle.digest('SHA-256', await file.arrayBuffer())) })
      }
      const r = await timeout(up.resultP, FileTransfers.timeoutMs * 2, { error: 'the computer didn’t confirm' })
      if (r.ok === true) {
        item.state = 'done'
        item.progress = 1
        item.name = typeof r.name === 'string' ? r.name : item.name
        item.where = typeof r.path === 'string' ? r.path : undefined
        this.changed()
      } else {
        this.fail(item, typeof r.error === 'string' ? r.error : 'Not saved on the computer.')
      }
    } catch (e) {
      this.fail(item, `Not sent: ${(e as Error).message}`)
    } finally {
      this.up.delete(id)
    }
  }

  // ---- messages from the computer ----
  handle(type: string, p: Record<string, unknown>) {
    const id = typeof p.id === 'string' ? p.id : ''
    if (!id) return
    const up = this.up.get(id)
    switch (type) {
      case 'file.accept':
        up?.accepted(true)
        break
      case 'file.reject':
        up?.accepted(typeof p.error === 'string' ? p.error : 'refused')
        break
      case 'file.ack':
        if (up) {
          const s = typeof p.seq === 'number' ? p.seq : -1
          if (s > up.acked) up.acked = s
          up.wake()
        }
        break
      case 'file.saved':
      case 'file.failed':
        if (up && !up.resultDone) {
          up.result({ ok: type === 'file.saved', ...p })
          up.accepted(typeof p.error === 'string' ? p.error : 'stopped')
          up.wake()
        }
        break
      case 'file.offer':
        this.receive(id, p)
        break
      case 'file.chunk': {
        const d = this.down.get(id)
        if (d) d.chain = d.chain.then(() => this.chunk(d, p))
        break
      }
      case 'file.done': {
        const d = this.down.get(id)
        if (d) d.chain = d.chain.then(() => this.done(d, p))
        break
      }
      case 'file.cancel': {
        const d = this.down.get(id)
        if (d) {
          this.down.delete(id)
          this.fail(d.item, 'Cancelled on the computer.')
        }
        if (up && !up.resultDone) up.result({ ok: false, error: 'Cancelled.' })
        break
      }
    }
  }

  // ---- computer → browser: the user asked the agent for a file, so it's accepted right away ----
  private receive(id: string, p: Record<string, unknown>) {
    const size = typeof p.size === 'number' ? p.size : 0
    const item: FileItem = { id, name: safeName(String(p.name ?? 'file')), size, toComputer: false, progress: 0, state: 'moving' }
    this.onNew(item)
    if (size <= 0 || size > MAX_BYTES) {
      this.send('file.reject', { id, error: 'too big for the browser' })
      return this.fail(item, `Too big (${humanSize(size)}).`)
    }
    this.down.set(id, { item, parts: [], received: 0, nextSeq: 0, chain: Promise.resolve() })
    this.send('file.accept', { id })
  }

  private async chunk(d: Down, p: Record<string, unknown>) {
    const id = d.item.id
    if (!this.down.has(id)) return
    let bytes: Uint8Array<ArrayBuffer>
    try {
      bytes = unb64(String(p.data ?? ''))
    } catch {
      bytes = new Uint8Array()
    }
    if (p.seq !== d.nextSeq) {
      // sent again after a lost one, or one after a gap: say what we have so far, in order
      this.send('file.ack', { id, seq: d.nextSeq - 1 })
      return
    }
    if (!bytes.length || d.received + bytes.length > d.item.size) return this.abort(d, 'The transfer got out of step.')
    d.parts.push(bytes)
    d.received += bytes.length
    d.nextSeq++
    d.item.progress = d.received / d.item.size
    this.send('file.ack', { id, seq: d.nextSeq - 1 })
    this.changed()
  }

  private async done(d: Down, p: Record<string, unknown>) {
    const id = d.item.id
    if (!this.down.delete(id)) return
    const blob = new Blob(d.parts)
    const hash = hexOf(await crypto.subtle.digest('SHA-256', await blob.arrayBuffer()))
    if (d.received !== d.item.size || hash !== p.sha256) {
      this.send('file.failed', { id, error: 'it arrived damaged' })
      return this.fail(d.item, 'Arrived damaged. Ask again.')
    }
    d.item.state = 'done'
    d.item.progress = 1
    d.item.blob = blob
    d.item.where = URL.createObjectURL(blob)
    this.send('file.saved', { id, name: d.item.name, size: d.item.size })
    this.changed()
  }

  private abort(d: Down, why: string) {
    this.down.delete(d.item.id)
    this.send('file.failed', { id: d.item.id, error: why })
    this.fail(d.item, why)
  }
}
