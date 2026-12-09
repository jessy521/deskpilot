import { afterEach, describe, expect, it, vi } from 'vitest'
import { channelKeys, PairKeys } from './e2ee'
import { backoffMs, ControlSocket, envelope, type Message } from './socket'

class FakeWs {
  sent: string[] = []
  readyState = 1
  onopen: ((e: Event) => void) | null = null
  onmessage: ((e: MessageEvent) => void) | null = null
  onclose: ((e: CloseEvent) => void) | null = null
  onerror: ((e: Event) => void) | null = null
  send(d: string) {
    this.sent.push(d)
  }
  close() {}
  open() {
    this.onopen?.(new Event('open'))
  }
  receive(obj: unknown) {
    this.onmessage?.({ data: JSON.stringify(obj) } as MessageEvent)
  }
  drop() {
    this.onclose?.({} as CloseEvent)
  }
}

async function setup() {
  const keys = await channelKeys(new Uint8Array(32).fill(9))
  const mine = new PairKeys(keys, 'dev-1', 'browser-1')
  const computer = new PairKeys(keys, 'dev-1', 'browser-1') // the other end of the same channel
  const sockets: FakeWs[] = []
  const got: Message[] = []
  const conn: boolean[] = []
  let rejected = 0
  const s = new ControlSocket(() => 'wss://x/ws/phone', mine, {
    onMessage: (m) => got.push(m),
    onConnection: (c) => conn.push(c),
    onRejected: () => void rejected++,
  }, () => {
    const w = new FakeWs()
    sockets.push(w)
    return w
  })
  return { s, sockets, got, conn, computer, rejected: () => rejected }
}

const flush = () => new Promise((r) => setTimeout(r, 0))

afterEach(() => vi.useRealTimers())

describe('ControlSocket', () => {
  it('seals what it sends and opens what the computer sends', async () => {
    const { s, sockets, got, computer } = await setup()
    s.connect()
    sockets[0].open()
    await s.send('stream.start', {})
    const env = JSON.parse(sockets[0].sent[0])
    expect(env.type).toBe('e2ee.msg')
    expect(env.payload.from).toBe('browser-1')
    expect(JSON.stringify(env)).not.toContain('stream.start') // only ciphertext on the wire
    expect(await computer.openJson(env.payload.c, 'p2d')).toMatchObject({ type: 'stream.start' })

    const c = await computer.sealJson({ type: 'stream.key', payload: { key: 'k1' } }, 'd2p')
    sockets[0].receive(envelope('e2ee.msg', { to: 'browser-1', c }))
    sockets[0].receive(envelope('e2ee.msg', { to: 'someone-else', c: 'xx' }))
    sockets[0].receive(envelope('device.status', { online: true }))
    for (let i = 0; i < 5; i++) await flush()
    expect(got).toEqual([
      { type: 'stream.key', payload: { key: 'k1' } },
      { type: 'device.status', payload: { online: true } },
    ])
  })

  it('holds messages while disconnected and sends them after connecting', async () => {
    const { s, sockets } = await setup()
    s.connect()
    await s.send('chat.user', { text: 'hi' })
    expect(sockets[0].sent).toHaveLength(0)
    sockets[0].open()
    expect(sockets[0].sent).toHaveLength(1)
  })

  it('reconnects with backoff after a drop', async () => {
    vi.useFakeTimers()
    const { s, sockets, conn } = await setup()
    s.connect()
    sockets[0].open()
    sockets[0].drop()
    expect(conn).toEqual([true, false])
    vi.advanceTimersByTime(backoffMs(0) - 1)
    expect(sockets).toHaveLength(1)
    vi.advanceTimersByTime(1)
    expect(sockets).toHaveLength(2)
    sockets[1].open()
    expect(conn).toEqual([true, false, true])
    s.close()
    sockets[1].drop()
    vi.advanceTimersByTime(60_000)
    expect(sockets).toHaveLength(2) // closed: no more reconnects
  })

  it('tells when the computer no longer knows this browser', async () => {
    const { s, sockets, rejected } = await setup()
    s.connect()
    sockets[0].open()
    sockets[0].receive(envelope('e2ee.reject', { to: 'browser-1', reason: 'not paired' }))
    await flush()
    expect(rejected()).toBe(1)
  })

  it('wake goes to the server as a plain envelope (no content)', async () => {
    const { s, sockets } = await setup()
    s.connect()
    sockets[0].open()
    s.sendPlain('wake')
    const env = JSON.parse(sockets[0].sent[0])
    expect(env.type).toBe('wake')
    expect(env.payload).toEqual({})
  })

  it('backoff grows to 10 s', () => {
    expect([0, 1, 2, 3, 4, 5].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 10000, 10000])
  })
})
