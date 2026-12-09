/**
 * End-to-end encryption with each paired computer. Mirrors desktop/deskpilot_agent/e2ee.py and
 * mobile/lib/core/e2ee.dart exactly (labels, associated data, byte layout); e2ee.test.ts checks the shared
 * vectors. WebCrypto only.
 *
 * Pairing: the computer's link carries its public key and a pairing secret that never reach the server.
 * This browser derives the pair key from X25519(browser, computer) + the secret and proves its public key to
 * the computer with HMAC(secret, transcript). Only the keys derived from the pair key are kept, as
 * non-extractable CryptoKeys: page script can use them but never read them out.
 */

const PAIR_PROTOCOL = 'deskpilot-pair-v1'
export const MAX_SKEW_S = 300

const te = new TextEncoder()
const td = new TextDecoder()
const subtle = () => globalThis.crypto.subtle

export class UnsupportedBrowser extends Error {
  constructor() {
    super('This browser is too old for Lapwing. Please update it (Chrome, Edge, Firefox or Safari 17 and later).')
  }
}

export const concat = (...parts: Uint8Array[]): Uint8Array<ArrayBuffer> => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0))
  let i = 0
  for (const p of parts) {
    out.set(p, i)
    i += p.length
  }
  return out
}

const buf = (b: Uint8Array): Uint8Array<ArrayBuffer> => new Uint8Array(b)

// ---- encodings ----
export function b64e(b: Uint8Array): string {
  let s = ''
  for (const x of b) s += String.fromCharCode(x)
  return btoa(s)
}
export function b64d(s: string): Uint8Array<ArrayBuffer> {
  const bin = atob(s)
  const out = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i)
  return out
}
export const b64ue = (b: Uint8Array) => b64e(b).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
export const b64ud = (s: string) => b64d(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (s.length % 4)) % 4))
export const hex = (b: Uint8Array) => Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('')
export const unhex = (s: string) => new Uint8Array(s.match(/../g)!.map((h) => parseInt(h, 16)))

// ---- primitives ----
export async function sha256(data: Uint8Array): Promise<Uint8Array<ArrayBuffer>> {
  return new Uint8Array(await subtle().digest('SHA-256', buf(data)))
}

export async function hmacSha256(key: Uint8Array, data: Uint8Array): Promise<Uint8Array<ArrayBuffer>> {
  const k = await subtle().importKey('raw', buf(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign'])
  return new Uint8Array(await subtle().sign('HMAC', k, buf(data)))
}

const hkdfParams = (info: string, salt: Uint8Array) =>
  ({ name: 'HKDF', hash: 'SHA-256', salt: buf(salt), info: te.encode(info) }) as HkdfParams

/** HKDF-SHA256 to raw bytes (pairing; the channel keys use [deriveAesKey] instead). An empty salt equals
 * HashLen zero bytes, as in Python's salt=None. */
export async function hkdf(secret: Uint8Array, info: string, salt: Uint8Array = new Uint8Array(), length = 32) {
  const k = await subtle().importKey('raw', buf(secret), 'HKDF', false, ['deriveBits'])
  return new Uint8Array(await subtle().deriveBits(hkdfParams(info, salt), k, length * 8))
}

/** HKDF-SHA256(secret, info) as a non-extractable AES-256-GCM key. */
async function deriveAesKey(secret: CryptoKey, info: string): Promise<CryptoKey> {
  return subtle().deriveKey(hkdfParams(info, new Uint8Array()), secret, { name: 'AES-GCM', length: 256 }, false, [
    'encrypt',
    'decrypt',
  ])
}

const toAes = (k: CryptoKey | Uint8Array): Promise<CryptoKey> =>
  k instanceof Uint8Array
    ? subtle().importKey('raw', buf(k), 'AES-GCM', false, ['encrypt', 'decrypt'])
    : Promise.resolve(k)

/** nonce(12) ‖ ciphertext ‖ tag(16), like Python's AESGCM. */
export async function seal(key: CryptoKey | Uint8Array, plaintext: Uint8Array, aad: Uint8Array, nonce?: Uint8Array) {
  const n = buf(nonce ?? crypto.getRandomValues(new Uint8Array(12)))
  const ct = await subtle().encrypt(
    { name: 'AES-GCM', iv: n, additionalData: buf(aad) },
    await toAes(key),
    buf(plaintext),
  )
  return concat(n, new Uint8Array(ct))
}

export async function unseal(key: CryptoKey | Uint8Array, box: Uint8Array, aad: Uint8Array) {
  const pt = await subtle().decrypt(
    { name: 'AES-GCM', iv: buf(box.subarray(0, 12)), additionalData: buf(aad) },
    await toAes(key),
    buf(box.subarray(12)),
  )
  return new Uint8Array(pt)
}

// ---- X25519 ----
export async function x25519Supported(): Promise<boolean> {
  try {
    await subtle().generateKey({ name: 'X25519' }, false, ['deriveBits'])
    return true
  } catch {
    return false
  }
}

export async function rawPub(pub: CryptoKey): Promise<Uint8Array<ArrayBuffer>> {
  return new Uint8Array(await subtle().exportKey('raw', pub))
}

export async function x25519Shared(priv: CryptoKey, peerPub: Uint8Array): Promise<Uint8Array<ArrayBuffer>> {
  const pub = await subtle().importKey('raw', buf(peerPub), { name: 'X25519' }, true, [])
  return new Uint8Array(await subtle().deriveBits({ name: 'X25519', public: pub } as EcdhKeyDeriveParams, priv, 256))
}

/** Client id: the first 16 characters of base64url(SHA-256(public key)), as for phones. */
export const clientIdOf = async (pub: Uint8Array) => b64ue(await sha256(pub)).slice(0, 16)

// ---- pairing ----
export const transcript = (offerId: string, laptopPub: Uint8Array, clientPub: Uint8Array) =>
  concat(te.encode(`${PAIR_PROTOCOL}|${offerId}|`), laptopPub, clientPub)

export const claimMac = (secret: Uint8Array, offerId: string, laptopPub: Uint8Array, clientPub: Uint8Array) =>
  hmacSha256(secret, concat(te.encode('claim|'), transcript(offerId, laptopPub, clientPub)))

/** The computer's proof, for a browser the phone added: made with the secret from this browser's own QR, which
 * reached the computer only through the phone's encrypted channel (the server never sees it). */
export const introMac = (secret: Uint8Array, requestId: string, laptopPub: Uint8Array, browserPub: Uint8Array) =>
  hmacSha256(secret, concat(te.encode('intro|'), transcript(requestId, laptopPub, browserPub)))

export async function pairKey(
  shared: Uint8Array,
  secret: Uint8Array,
  offerId: string,
  laptopPub: Uint8Array,
  clientPub: Uint8Array,
) {
  const salt = await sha256(transcript(offerId, laptopPub, clientPub))
  return hkdf(concat(shared, secret), 'pair key', salt)
}

// ---- per-computer channel ----
export type Direction = 'p2d' | 'd2p'

/** The four channel keys of one computer, as stored (non-extractable). */
export interface ChannelKeys {
  p2d: CryptoKey
  d2p: CryptoKey
  inputP2d: CryptoKey
  inputD2p: CryptoKey
}

/** Derives the channel keys from a pair key; the pair key itself isn't kept. */
export async function channelKeys(pairKeyBytes: Uint8Array): Promise<ChannelKeys> {
  const k = await subtle().importKey('raw', buf(pairKeyBytes), 'HKDF', false, ['deriveKey'])
  return {
    p2d: await deriveAesKey(k, 'msg p2d'),
    d2p: await deriveAesKey(k, 'msg d2p'),
    inputP2d: await deriveAesKey(k, 'input p2d'),
    inputD2p: await deriveAesKey(k, 'input d2p'),
  }
}

/** A random single-use message id (the receiver rejects one it has seen before). */
export const messageId = () => hex(crypto.getRandomValues(new Uint8Array(16)))

export class PairKeys {
  private seen = new Set<string>()
  private order: string[] = []
  readonly deviceId: string
  readonly clientId: string
  private keys: ChannelKeys

  constructor(keys: ChannelKeys, deviceId: string, clientId: string) {
    this.keys = keys
    this.deviceId = deviceId
    this.clientId = clientId
  }

  private aad = (dir: Direction) => te.encode(`${this.deviceId}|${this.clientId}|${dir}`)
  private key(dir: Direction, input: boolean) {
    return dir === 'p2d' ? (input ? this.keys.inputP2d : this.keys.p2d) : input ? this.keys.inputD2p : this.keys.d2p
  }

  async sealJson(obj: Record<string, unknown>, dir: Direction, input = false): Promise<string> {
    const body = { ...obj, _id: messageId(), _ts: Math.floor(Date.now() / 1000) }
    return b64e(await seal(this.key(dir, input), te.encode(JSON.stringify(body)), this.aad(dir)))
  }

  /** Decrypts and checks freshness and replay; throws on anything wrong. */
  async openJson(box: string, dir: Direction, input = false): Promise<Record<string, unknown>> {
    let obj: Record<string, unknown>
    try {
      obj = JSON.parse(td.decode(await unseal(this.key(dir, input), b64d(box), this.aad(dir))))
    } catch {
      throw new Error('cannot decrypt')
    }
    const ts = Number(obj._ts ?? 0)
    const id = String(obj._id ?? '')
    delete obj._ts
    delete obj._id
    if (Math.abs(Date.now() / 1000 - ts) > MAX_SKEW_S) throw new Error('stale message')
    if (this.seen.has(id)) throw new Error('replayed message')
    this.seen.add(id)
    this.order.push(id)
    if (this.order.length > 5000) this.seen.delete(this.order.shift()!)
    return obj
  }
}
