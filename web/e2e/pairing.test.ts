/**
 * End to end, without a browser window: the real Go server, the browser client's own code (api, pair,
 * socket, e2ee), and a simulated computer that does what desktop/deskpilot_agent/pair.py and
 * connection/secure.py do. Checks pairing by link, then an encrypted round trip the server can't read.
 *
 *   npm run e2e        (needs Go; builds ../backend into a temp folder)
 *
 * Video and take-over over LiveKit need a real computer; they're checked by hand (docs/ROADMAP.md).
 */
import { type ChildProcess, execFileSync, spawn } from 'node:child_process'
import { mkdtempSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'

// IndexedDB isn't in Node: the browser's key store, in memory (same API as src/store.ts)
vi.mock('../src/store', async () => {
  const { clientIdOf, rawPub } = await import('../src/e2ee')
  const db = new Map<string, unknown>()
  return {
    identity: async () => {
      if (!db.has('identity')) {
        const pair = (await crypto.subtle.generateKey({ name: 'X25519' }, false, ['deriveBits'])) as CryptoKeyPair
        const pub = await rawPub(pair.publicKey)
        db.set('identity', { priv: pair.privateKey, pub, id: await clientIdOf(pub) })
      }
      return db.get('identity')
    },
    saveComputer: async (id: string, c: unknown) => void db.set(`computer:${id}`, c),
    computerKeys: async (id: string) => db.get(`computer:${id}`),
  }
})

const { register, devices } = await import('../src/api')
const { parsePairing, pairWith } = await import('../src/pair')
const { ControlSocket } = await import('../src/socket')
const { computerKeys, identity } = await import('../src/store')
const { b64d, b64ue, channelKeys, claimMac, hex, hmacSha256, PairKeys, pairKey, rawPub, sha256, transcript, x25519Shared } = await import(
  '../src/e2ee'
)
const { socketUrl } = await import('../src/api')

let server: ChildProcess
let base = ''
const realFetch = globalThis.fetch

const freePort = () =>
  new Promise<number>((resolve) => {
    const s = createServer().listen(0, () => {
      const port = (s.address() as { port: number }).port
      s.close(() => resolve(port))
    })
  })

beforeAll(async () => {
  const dir = mkdtempSync(join(tmpdir(), 'lapwing-e2e-'))
  const bin = join(dir, 'server')
  execFileSync('go', ['build', '-o', bin, './cmd/server'], { cwd: join(__dirname, '..', '..', 'backend') })
  const port = await freePort()
  base = `http://127.0.0.1:${port}`
  server = spawn(bin, [], {
    env: { ...process.env, DP_ADDR: `127.0.0.1:${port}`, DP_DB_PATH: join(dir, 't.db'), DP_ALLOW_SIGNUP: 'true',
      DP_JWT_SECRET: 'e2e-secret-e2e-secret-e2e-secret-e2e!', LIVEKIT_URL: '', LIVEKIT_API_KEY: '', LIVEKIT_API_SECRET: '' },
    stdio: 'ignore',
  })
  for (let i = 0; i < 100; i++) {
    try {
      if ((await realFetch(`${base}/healthz`)).ok) break
    } catch {
      /* starting */
    }
    await new Promise((r) => setTimeout(r, 100))
  }
  // the page's relative URLs and location, as if served by this server at /app
  vi.stubGlobal('fetch', (path: string, init?: RequestInit) => realFetch(`${base}${path}`, init))
  vi.stubGlobal('location', { origin: base, href: `${base}/app/`, protocol: 'http:' })
}, 120_000)

afterAll(() => {
  server?.kill()
  vi.unstubAllGlobals()
})

const te = new TextEncoder()
const sha = async (s: string) => hex(await sha256(te.encode(s)))
const randomToken = () => b64ue(crypto.getRandomValues(new Uint8Array(24)))

/** A computer offering to pair, as pair.py does. */
async function computerOffers() {
  const pair = (await crypto.subtle.generateKey({ name: 'X25519' }, true, ['deriveBits'])) as CryptoKeyPair
  const pub = await rawPub(pair.publicKey)
  const claimToken = randomToken()
  const deviceToken = randomToken()
  const secret = crypto.getRandomValues(new Uint8Array(16))
  const r = await realFetch(`${base}/api/pairing/offer`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token_hash: await sha(claimToken), device_token_hash: await sha(deviceToken), name: 'Test Mac', os: 'darwin' }),
  })
  const { offer_id: offerId } = await r.json()
  const q = new URLSearchParams({ v: '1', u: base, o: offerId, t: claimToken, x: b64ue(secret), k: b64ue(pub), n: 'Test Mac' })
  return { priv: pair.privateKey, pub, secret, offerId, deviceToken, link: `${base}/app/pair#${q}` }
}

describe('browser client end to end', () => {
  it('pairs by link and talks end-to-end encrypted through the real server', async () => {
    await register(`e2e-${Date.now()}@example.com`, 'correct horse battery')
    const c = await computerOffers()

    // the browser: open the link, claim
    const link = parsePairing(c.link)!
    expect(link).not.toBeNull()
    const { deviceId } = await pairWith(link)
    expect((await devices()).map((d) => d.id)).toContain(deviceId)

    // the computer: read the claim, check the proof, derive the same key
    const poll = await (await realFetch(`${base}/api/pairing/offer/${c.offerId}`, {
      headers: { Authorization: `Bearer ${c.deviceToken}` },
    })).json()
    expect(poll.status).toBe('claimed')
    const clientPub = b64d(poll.phone.pub)
    expect(hex(b64d(poll.phone.mac))).toBe(hex(await claimMac(c.secret, c.offerId, c.pub, clientPub)))
    const me = await identity()
    expect(hex(clientPub)).toBe(hex(me.pub))
    const computerSide = new PairKeys(
      await channelKeys(await pairKey(await x25519Shared(c.priv, clientPub), c.secret, c.offerId, c.pub, clientPub)),
      deviceId,
      me.id,
    )

    // the computer connects (device token) and answers stream.start with a key
    const wire: string[] = []
    const computerWs = new WebSocket(`${base.replace('http', 'ws')}/ws/device?token=${c.deviceToken}`)
    await new Promise((r) => computerWs.addEventListener('open', r))
    const gotStart = new Promise<void>((resolve) => {
      computerWs.addEventListener('message', async (e) => {
        wire.push(String(e.data))
        const env = JSON.parse(String(e.data))
        if (env.type !== 'e2ee.msg') return
        const inner = await computerSide.openJson(env.payload.c, 'p2d')
        if (inner.type !== 'stream.start') return
        const box = await computerSide.sealJson({ type: 'stream.key', payload: { key: 'media-key-1' } }, 'd2p')
        computerWs.send(JSON.stringify({ v: 1, type: 'e2ee.msg', id: crypto.randomUUID(), ts: Date.now(), payload: { to: me.id, c: box } }))
        resolve()
      })
    })

    // the browser connects with its stored keys and asks for the screen
    const stored = await computerKeys(deviceId)
    const got: { type: string; payload: Record<string, unknown> }[] = []
    const keyArrived = new Promise<void>((resolve) => {
      const s = new ControlSocket(() => socketUrl(deviceId), new PairKeys(stored!.keys, deviceId, me.id), {
        onConnection: (up) => {
          if (up) void s.send('stream.start', {})
        },
        onRejected: () => {},
        onMessage: (m) => {
          got.push(m)
          if (m.type === 'stream.key') {
            s.close()
            resolve()
          }
        },
      })
      s.connect()
    })
    await gotStart
    await keyArrived
    computerWs.close()

    expect(got.find((m) => m.type === 'stream.key')?.payload).toEqual({ key: 'media-key-1' })
    // what the server relayed: only ciphertext
    expect(wire.join('\n')).not.toContain('stream.start')
  }, 30_000)

  it('an invite: a guest joins with the link, the computer checks its proof, lets it in, and only it is told', async () => {
    const { guestToken, guestSocketUrl, parseInvite, startGuest } = await import('../src/guest')
    // a paired computer (pairing as above), which makes an invite
    await register(`e2e-inv-${Date.now()}@example.com`, 'correct horse battery')
    const c = await computerOffers()
    const { deviceId } = await pairWith(parsePairing(c.link)!)
    const secret = crypto.getRandomValues(new Uint8Array(16))
    const inviteId = b64ue(crypto.getRandomValues(new Uint8Array(12)))
    const made = await realFetch(`${base}/api/invites`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${c.deviceToken}` },
      body: JSON.stringify({ id: inviteId, token_hash: await sha(await guestToken(secret)), expires_at: Math.floor(Date.now() / 1000) + 600 }),
    })
    expect(made.status).toBe(200)
    const frag = `#s=${b64ue(secret)}&k=${b64ue(c.pub)}&d=${deviceId}&n=Test%20Mac&o=darwin&c=0`
    const link = parseInvite(inviteId, frag)!

    // the computer listens
    const computerWs = new WebSocket(`${base.replace('http', 'ws')}/ws/device?token=${c.deviceToken}`)
    await new Promise((r) => computerWs.addEventListener('open', r))
    const computerGot = new Promise<Record<string, unknown>>((resolve) =>
      computerWs.addEventListener('message', (e) => {
        const env = JSON.parse(String(e.data))
        if (env.type === 'guest.join') resolve(env.payload)
      }),
    )

    // the guest: a name, its proof, on the guest socket (no account)
    const guest = await startGuest(link, 'Ankit')
    const guestGot: { type: string; payload: Record<string, unknown> }[] = []
    const admitted = new Promise<void>((resolve) => {
      const s = new ControlSocket(() => guestSocketUrl(guest), guest.keys, {
        onConnection: (up) => up && s.sendPlain('guest.join', guest.join),
        onRejected: () => {},
        onMessage: (m) => {
          guestGot.push(m)
          if (m.type === 'guest.admitted') {
            s.close()
            resolve()
          }
        },
      })
      s.connect()
    })

    // the computer checks the proof (only the link's secret makes it) and derives the same key
    const join = await computerGot
    expect(join.invite).toBe(inviteId)
    expect(join.name).toBe('Ankit')
    const guestPub = b64d(String(join.pub))
    const mac = await hmacSha256(secret, new Uint8Array([...new TextEncoder().encode('guest|'), ...transcript(inviteId, c.pub, guestPub)]))
    expect(hex(b64d(String(join.mac)))).toBe(hex(mac))
    const keys = new PairKeys(
      await channelKeys(await pairKey(await x25519Shared(c.priv, guestPub), secret, inviteId, c.pub, guestPub)),
      deviceId,
      guest.clientId,
    )
    // let in: a sealed message for this invite only
    const box = await keys.sealJson({ type: 'guest.admitted', payload: { expires: 1, control: false } }, 'd2p')
    computerWs.send(JSON.stringify({ v: 1, type: 'e2ee.msg', id: crypto.randomUUID(), ts: Date.now(), payload: { to: guest.clientId, c: box, invite: inviteId } }))
    await admitted
    computerWs.close()
    expect(guestGot.find((m) => m.type === 'guest.admitted')?.payload).toEqual({ expires: 1, control: false })
  }, 30_000)

  it('refuses a pairing link made for another server', async () => {
    const c = await computerOffers()
    const link = parsePairing(c.link.replace(encodeURIComponent(base), encodeURIComponent('https://evil.example')))!
    await expect(pairWith(link)).rejects.toThrow('different Lapwing server')
  })
})
