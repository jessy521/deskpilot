// The guest's crypto must match the computer's (desktop/deskpilot_agent/invites.py). Values from Python with the
// same fixed keys: laptop key bytes 1..32, guest key bytes 33..64, secret bytes 100..115, invite "inv-test-0001".
import { afterEach, describe, expect, it, vi } from 'vitest'
import { b64ue, concat, hex, hmacSha256, pairKey, rawPub, transcript, unhex, x25519Shared } from './e2ee'
import { guestToken, inviteAlive, parseInvite } from './guest'

const range = (a: number, b: number) => Uint8Array.from({ length: b - a }, (_, i) => a + i)
const SECRET = range(100, 116)
const INVITE = 'inv-test-0001'

async function fixedKey(seed: Uint8Array) {
  const pkcs8 = concat(unhex('302e020100300506032b656e04220420'), seed)
  const priv = await crypto.subtle.importKey('pkcs8', pkcs8, { name: 'X25519' }, true, ['deriveBits'])
  const jwk = await crypto.subtle.exportKey('jwk', priv)
  delete jwk.d
  const pub = await crypto.subtle.importKey('jwk', { ...jwk, key_ops: [] }, { name: 'X25519' }, true, [])
  return { priv, pub: await rawPub(pub) }
}

describe('guest crypto matches the computer', () => {
  it('token, proof and key', async () => {
    const laptop = await fixedKey(range(1, 33))
    const guest = await fixedKey(range(33, 65))
    expect(await guestToken(SECRET)).toBe('cdwza0buc0DwqA8qW4UD4AqLDZEkTA4xKwa1_O-lzEY')
    const mac = await hmacSha256(SECRET, concat(new TextEncoder().encode('guest|'), transcript(INVITE, laptop.pub, guest.pub)))
    expect(hex(mac)).toBe('01cd4618a6119a44bba308f018363e75c383642f03221e8579dbd799421c447e')
    const key = await pairKey(await x25519Shared(guest.priv, laptop.pub), SECRET, INVITE, laptop.pub, guest.pub)
    expect(hex(key)).toBe('7a41525c07ddb5b54cd690b112fadc19ae6b87d5ff192cd7c813b7fa3403876a')
  })
})

describe('parseInvite', () => {
  const frag = `#s=${b64ue(SECRET)}&k=${b64ue(new Uint8Array(32).fill(2))}&d=dev-123456&n=Jess%27s%20Mac&o=windows&c=1`
  it('reads the link', () => {
    const l = parseInvite('inv-test-0001', frag)!
    expect(l.computerName).toBe("Jess's Mac")
    expect(l.computerIsMac).toBe(false)
    expect(l.control).toBe(true)
    expect(l.deviceId).toBe('dev-123456')
  })
  it('refuses a broken link', () => {
    expect(parseInvite('inv-test-0001', '#s=abc')).toBeNull()
    expect(parseInvite('bad id!', frag)).toBeNull()
    expect(parseInvite('inv-test-0001', frag.replace('&d=dev-123456', ''))).toBeNull()
  })
})

describe('inviteAlive', () => {
  const g = { link: { id: 'inv-test-0001' }, token: 't' } as unknown as Parameters<typeof inviteAlive>[0]
  const answer = (status: number | Error) =>
    vi.stubGlobal('fetch', async () => {
      if (status instanceof Error) throw status
      return new Response('{}', { status })
    })
  afterEach(() => vi.unstubAllGlobals())
  it('ended once the server no longer knows the invite', async () => {
    answer(404)
    expect(await inviteAlive(g)).toBe(false)
    answer(200)
    expect(await inviteAlive(g)).toBe(true)
  })
  it('keeps trying when it can not tell', async () => {
    answer(503)
    expect(await inviteAlive(g)).toBe(true)
    answer(new TypeError('offline'))
    expect(await inviteAlive(g)).toBe(true)
  })
})
