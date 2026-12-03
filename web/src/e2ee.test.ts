// The shared vectors from desktop/tests/test_e2ee.py (and mobile/test/e2ee_test.dart): all three must agree.
import { describe, expect, it } from 'vitest'
import {
  b64d,
  b64e,
  channelKeys,
  claimMac,
  clientIdOf,
  concat,
  hex,
  hkdf,
  PairKeys,
  pairKey,
  rawPub,
  seal,
  unhex,
  x25519Shared,
} from './e2ee'

const range = (a: number, b: number) => Uint8Array.from({ length: b - a }, (_, i) => a + i)
const SECRET = range(200, 216)
const OFFER = 'offer-1'
const V = {
  laptop_pub: '07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c',
  phone_pub: '5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b',
  phone_id: 'RFcTR5RVkYIiZ1Tp',
  K: 'd05b9047fb929d09a1e68c3c45c84cd5e8f248dc8b64ca661738141247618e29',
  mac: '14abd6c0ad82959d1eaf829891fc004ea844b34fcac4d557b50cc71889703f14',
  p2d: '8eb3397f96c729d5f8c45cec1474d890a7eecc0fe55188d0837455572504d6ee',
  d2p: '90187b05e2a8899b9e0898e1477dbc0bde3ed30af83e811382da99288c511426',
  input_p2d: '4379f7727302ecf94761fb0db91a0287e5aaadbcf188f1ad681013470755f4f3',
  input_d2p: 'e386acf1e67f14e914aea11877155be1e66c0bd8a02b88bc1f34722e83a6739b',
  box: '070707070707070707070707cd103736e9494f8d5b2ac6b48085de39d2b769814ac8fc051137d50817294be98c0910d6',
}

/** A fixed X25519 private key (test only: production keys are generated non-extractable). */
async function fixedKey(seed: Uint8Array) {
  const pkcs8 = concat(unhex('302e020100300506032b656e04220420'), seed)
  const priv = await crypto.subtle.importKey('pkcs8', pkcs8, { name: 'X25519' }, true, ['deriveBits'])
  const jwk = await crypto.subtle.exportKey('jwk', priv)
  delete jwk.d
  const pub = await crypto.subtle.importKey('jwk', { ...jwk, key_ops: [] }, { name: 'X25519' }, true, [])
  return { priv, pub: await rawPub(pub) }
}

async function setup() {
  const laptop = await fixedKey(range(1, 33))
  const phone = await fixedKey(range(33, 65))
  const k = await pairKey(await x25519Shared(phone.priv, laptop.pub), SECRET, OFFER, laptop.pub, phone.pub)
  return { laptop, phone, k }
}

describe('shared vectors', () => {
  it('pairing', async () => {
    const { laptop, phone, k } = await setup()
    expect(hex(laptop.pub)).toBe(V.laptop_pub)
    expect(hex(phone.pub)).toBe(V.phone_pub)
    expect(await clientIdOf(phone.pub)).toBe(V.phone_id)
    expect(hex(k)).toBe(V.K)
    const laptopSide = await pairKey(await x25519Shared(laptop.priv, phone.pub), SECRET, OFFER, laptop.pub, phone.pub)
    expect(hex(laptopSide)).toBe(V.K)
    expect(hex(await claimMac(SECRET, OFFER, laptop.pub, phone.pub))).toBe(V.mac)
  })

  it('channel keys and a sealed box', async () => {
    const { phone, k } = await setup()
    expect(hex(await hkdf(k, 'msg p2d'))).toBe(V.p2d)
    expect(hex(await hkdf(k, 'msg d2p'))).toBe(V.d2p)
    expect(hex(await hkdf(k, 'input p2d'))).toBe(V.input_p2d)
    expect(hex(await hkdf(k, 'input d2p'))).toBe(V.input_d2p)
    const id = await clientIdOf(phone.pub)
    const aad = new TextEncoder().encode(`dev-1|${id}|p2d`)
    const pt = new TextEncoder().encode('{"type":"chat.user"}')
    // the stored, non-extractable key gives the same box as the raw bytes
    const stored = await channelKeys(k)
    expect(hex(await seal(stored.p2d, pt, aad, new Uint8Array(12).fill(7)))).toBe(V.box)
    expect(hex(await seal(unhex(V.p2d), pt, aad, new Uint8Array(12).fill(7)))).toBe(V.box)
  })
})

describe('channel', () => {
  async function pair(clientId = 'RFcTR5RVkYIiZ1Tp') {
    const { k } = await setup()
    const keys = await channelKeys(k)
    return { a: new PairKeys(keys, 'dev-1', clientId), b: new PairKeys(keys, 'dev-1', clientId), keys }
  }

  it('round trip, replay, direction, other client, tamper and staleness', async () => {
    const { a, b, keys } = await pair()
    const box = await a.sealJson({ type: 'chat.user', payload: { text: 'hi' } }, 'p2d')
    expect(await b.openJson(box, 'p2d')).toEqual({ type: 'chat.user', payload: { text: 'hi' } })
    await expect(b.openJson(box, 'p2d')).rejects.toThrow('replayed')
    await expect(b.openJson(await a.sealJson({ type: 'x' }, 'p2d'), 'd2p')).rejects.toThrow('decrypt')
    const other = new PairKeys(keys, 'dev-1', 'otherclient')
    await expect(other.openJson(await a.sealJson({ type: 'x' }, 'p2d'), 'p2d')).rejects.toThrow('decrypt')
    const raw = b64d(await a.sealJson({ type: 'x' }, 'p2d'))
    raw[raw.length - 1] ^= 1
    await expect(b.openJson(b64e(raw), 'p2d')).rejects.toThrow('decrypt')
    const old = new TextEncoder().encode(JSON.stringify({ type: 'x', _id: 'a', _ts: Math.floor(Date.now() / 1000) - 900 }))
    const aad = new TextEncoder().encode('dev-1|RFcTR5RVkYIiZ1Tp|p2d')
    await expect(b.openJson(b64e(await seal(keys.p2d, old, aad)), 'p2d')).rejects.toThrow('stale')
  })

  it('input channel uses its own keys', async () => {
    const { a, b } = await pair()
    const box = await a.sealJson({ t: 'click', x: 0.5, y: 0.5 }, 'p2d', true)
    await expect(b.openJson(box, 'p2d')).rejects.toThrow('decrypt')
    const box2 = await a.sealJson({ t: 'click', x: 0.5, y: 0.5 }, 'p2d', true)
    expect(await b.openJson(box2, 'p2d', true)).toEqual({ t: 'click', x: 0.5, y: 0.5 })
  })
})
