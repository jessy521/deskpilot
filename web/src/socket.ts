/**
 * The control channel to one computer, over the server's WebSocket (same behaviour as the phone's
 * mobile/lib/core/control_socket.dart): ping every 15 s, reconnect with backoff, a small outbox for messages
 * sent while disconnected, and a check when the tab comes back.
 *
 * Content is only ever `e2ee.msg {from: clientId, c}` sealed with this browser's keys; the server adds
 * `device.status` and `error` itself (unencrypted, no content).
 */
import type { PairKeys } from './e2ee'

export interface Envelope {
  v: 1
  type: string
  id: string
  ts: number
  session_id?: string
  payload: Record<string, unknown>
}

export type Message = { type: string; payload: Record<string, unknown> }

export interface SocketEvents {
  onMessage(m: Message): void
  onConnection(connected: boolean): void
  /** The computer doesn't know this browser's key (removed there): pair again. Guests: let in was refused, or the
   * invite ended (the computer's reason). */
  onRejected(reason: string): void
}

const MAX_OUTBOX = 50
const MAX_OUTBOX_AGE_MS = 30_000
const MAX_BACKOFF_MS = 10_000
const PING_MS = 15_000

export const envelope = (type: string, payload: Record<string, unknown>, sessionId?: string): Envelope => ({
  v: 1,
  type,
  id: crypto.randomUUID(),
  ts: Date.now(),
  ...(sessionId ? { session_id: sessionId } : {}),
  payload,
})

export const backoffMs = (attempt: number) => Math.min(MAX_BACKOFF_MS, 1000 * 2 ** attempt)

type WsLike = Pick<WebSocket, 'send' | 'close'> & {
  bufferedAmount?: number
  onopen: ((e: Event) => void) | null
  onmessage: ((e: MessageEvent) => void) | null
  onclose: ((e: CloseEvent) => void) | null
  onerror: ((e: Event) => void) | null
}

export class ControlSocket {
  connected = false
  private ws: WsLike | null = null
  private closed = false
  private attempt = 0
  private retry: ReturnType<typeof setTimeout> | undefined
  private ping: ReturnType<typeof setInterval> | undefined
  private outbox: [number, string][] = []
  private lastRx = 0
  private inbox: Promise<void> = Promise.resolve() // decrypting is async: handle messages strictly in order
  readonly sessionId = crypto.randomUUID()
  private url: () => string
  private keys: PairKeys
  private ev: SocketEvents
  private open: (url: string) => WsLike

  constructor(url: () => string, keys: PairKeys, ev: SocketEvents, open: (url: string) => WsLike = (u) => new WebSocket(u)) {
    this.url = url
    this.keys = keys
    this.ev = ev
    this.open = open
  }

  /** Bytes handed to the socket but not sent yet (big uploads wait for this to drain). */
  get buffered(): number {
    return this.ws?.bufferedAmount ?? 0
  }

  connect() {
    if (this.closed || this.ws) return
    const ws = this.open(this.url())
    this.ws = ws
    ws.onopen = () => {
      this.attempt = 0
      this.connected = true
      this.ev.onConnection(true)
      this.flush()
      clearInterval(this.ping)
      this.ping = setInterval(() => this.sendRaw(envelope('ping', {})), PING_MS)
    }
    ws.onmessage = (e) => {
      this.lastRx = Date.now()
      const raw = String(e.data)
      this.inbox = this.inbox.then(() => this.receive(raw)).catch(() => {})
    }
    ws.onclose = () => this.dropped()
    ws.onerror = () => this.dropped()
  }

  private outgoing: Promise<void> = Promise.resolve()

  /** Seal and send one message to the computer (in the order of the calls; sealing is async). */
  send(type: string, payload: Record<string, unknown>): Promise<void> {
    this.outgoing = this.outgoing.then(async () => {
      const c = await this.keys.sealJson({ type, payload, session_id: this.sessionId }, 'p2d')
      this.sendRaw(envelope('e2ee.msg', { from: this.keys.clientId, c }, this.sessionId))
    }).catch(() => {})
    return this.outgoing
  }

  /** A message the server relays unencrypted: `wake` (no content), or a guest's `guest.join` (its public key, name
   * and the proof only the invite link can make; nothing secret). */
  sendPlain(type: 'wake' | 'guest.join', payload: Record<string, unknown> = {}) {
    this.sendRaw(envelope(type, payload))
  }

  private sendRaw(env: Envelope) {
    if (this.closed) return
    const data = JSON.stringify(env)
    if (!this.connected || !this.ws) {
      this.outbox.push([Date.now(), data])
      if (this.outbox.length > MAX_OUTBOX) this.outbox.shift()
      return
    }
    try {
      this.ws.send(data)
    } catch {
      this.outbox.push([Date.now(), data])
      this.dropped()
    }
  }

  private flush() {
    const now = Date.now()
    const pending = this.outbox.filter(([t]) => now - t < MAX_OUTBOX_AGE_MS).map(([, d]) => d)
    this.outbox = []
    for (const d of pending) this.ws?.send(d)
  }

  private async receive(raw: string) {
    let env: Envelope
    try {
      env = JSON.parse(raw)
      if (env.v !== 1) return
    } catch {
      return
    }
    const p = env.payload ?? {}
    if (env.type === 'e2ee.msg') {
      if (p.to !== undefined && p.to !== this.keys.clientId) return // a copy for another device
      try {
        const inner = await this.keys.openJson(String(p.c), 'd2p')
        this.ev.onMessage({ type: String(inner.type), payload: (inner.payload as Record<string, unknown>) ?? {} })
      } catch {
        /* not for us, stale or replayed: dropped */
      }
      return
    }
    if (env.type === 'e2ee.reject') {
      if (p.to === undefined || p.to === this.keys.clientId) this.ev.onRejected(String(p.reason ?? ''))
      return
    }
    if (env.type === 'pong') return
    this.ev.onMessage({ type: env.type, payload: p }) // device.status, error: from the server itself
  }

  private dropped() {
    const ws = this.ws
    if (!ws) return
    this.ws = null
    ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null
    try {
      ws.close()
    } catch {
      /* already closed */
    }
    clearInterval(this.ping)
    if (this.connected) {
      this.connected = false
      this.ev.onConnection(false)
    }
    if (this.closed) return
    clearTimeout(this.retry)
    this.retry = setTimeout(() => this.connect(), backoffMs(this.attempt++))
  }

  /** The tab is visible again: if the socket doesn't answer a ping within 5 s, reconnect now. */
  check() {
    if (this.closed) return
    if (!this.ws) {
      this.attempt = 0
      clearTimeout(this.retry)
      this.connect()
      return
    }
    const sent = Date.now()
    this.sendRaw(envelope('ping', {}))
    setTimeout(() => {
      if (this.lastRx < sent && !this.closed) {
        this.attempt = 0
        this.dropped()
      }
    }, 5000)
  }

  close() {
    this.closed = true
    clearTimeout(this.retry)
    clearInterval(this.ping)
    const ws = this.ws
    this.ws = null
    if (ws) {
      ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null
      ws.close()
    }
  }
}
