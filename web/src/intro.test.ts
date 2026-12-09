// Pairing with the phone: the computer's proof and the pair key must match the computer's
// (desktop/tests/test_add_browser.py, same fixed keys: laptop bytes 1..32, browser 101..132, secret 200..215).
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { b64ue, concat, hex, introMac, pairKey, rawPub, unhex, x25519Shared } from './e2ee'

const range = (a: number, b: number) => Uint8Array.from({ length: b - a }, (_, i) => a + i)
const SECRET = range(200, 216)
const REQUEST = 'req-abcdefgh'

async function fixedKey(seed: Uint8Array) {
  const pkcs8 = concat(unhex('302e020100300506032b656e04220420'), seed)
  const priv = await crypto.subtle.importKey('pkcs8', pkcs8, { name: 'X25519' }, true, ['deriveBits'])
  const jwk = await crypto.subtle.exportKey('jwk', priv)
  delete jwk.d
  const pub = await crypto.subtle.importKey('jwk', { ...jwk, key_ops: [] }, { name: 'X25519' }, true, [])
  return { priv, pub: await rawPub(pub) }
}

const saved: Record<string, { name: string }> = {}
let me: { priv: CryptoKey; pub: Uint8Array }
vi.mock('./store', () => ({
  identity: async () => me,
  saveComputer: async (id: string, c: { name: string }) => {
    saved[id] = c
  },
}))

const { acceptIntro, introLink } = await import('./pair')

beforeEach(async () => {
  me = await fixedKey(range(101, 133))
  for (const k of Object.keys(saved)) delete saved[k]
})

describe('pairing with the phone', () => {
  it('the proof and the key match the computer’s', async () => {
    const laptop = await fixedKey(range(1, 33))
    const mac = await introMac(SECRET, REQUEST, laptop.pub, me.pub)
    expect(b64ue(mac)).toBe('TsEEGOccFy7vp7qVNJE803ZwmIkpRr9UiTZS8FoIhg8')
    const key = await pairKey(await x25519Shared(me.priv, laptop.pub), SECRET, REQUEST, laptop.pub, me.pub)
    expect(hex(key)).toBe('04d099e274364c34e06edeb5ef5d73d55c6a5c195364db1b5814caaf045994e4')
  })

  it('keeps a computer whose proof checks out', async () => {
    const laptop = await fixedKey(range(1, 33))
    const mac = await introMac(SECRET, REQUEST, laptop.pub, me.pub)
    const name = await acceptIntro({ device_id: 'dev-1', name: 'MacBook Pro', laptop_pub: b64ue(laptop.pub), mac: b64ue(mac) },
      REQUEST, SECRET)
    expect(name).toBe('MacBook Pro')
    expect(saved['dev-1'].name).toBe('MacBook Pro')
  })

  it('ignores one whose proof doesn’t (a key swapped on the way)', async () => {
    const laptop = await fixedKey(range(1, 33))
    const other = await fixedKey(range(33, 65))
    const mac = await introMac(SECRET, REQUEST, laptop.pub, me.pub)
    await expect(acceptIntro({ device_id: 'dev-1', name: 'Mac', laptop_pub: b64ue(other.pub), mac: b64ue(mac) }, REQUEST, SECRET))
      .rejects.toThrow('didn’t check out')
    const wrongSecret = await introMac(range(0, 16), REQUEST, laptop.pub, me.pub)
    await expect(acceptIntro({ device_id: 'dev-1', name: 'Mac', laptop_pub: b64ue(laptop.pub), mac: b64ue(wrongSecret) }, REQUEST, SECRET))
      .rejects.toThrow('didn’t check out')
    expect(saved).toEqual({})
  })

  it('the QR link carries what the phone needs', () => {
    const link = introLink('https://lapwing.club', REQUEST, me.pub, SECRET, 'Chrome on Mac')
    const u = new URL(link)
    expect(u.protocol).toBe('lapwing:')
    expect(u.host + u.pathname).toBe('add-browser')
    const q = u.searchParams
    expect([q.get('v'), q.get('u'), q.get('r'), q.get('n')]).toEqual(['1', 'https://lapwing.club', REQUEST, 'Chrome on Mac'])
    expect(q.get('k')).toBe(b64ue(me.pub))
    expect(q.get('x')).toBe(b64ue(SECRET))
  })
})
