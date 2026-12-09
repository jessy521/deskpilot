/**
 * Joining an invite (someone sent you a link to watch their computer; no account). Mirrors
 * desktop/deskpilot_agent/invites.py: the link's fragment holds the invite's secret and the computer's key, which
 * never reach the server. The guest token (for the server) and the pair key (with the computer) both come from the
 * secret; the guest proves it saw the link with a MAC over its public key, and the person at the computer then
 * lets it in or not. The guest's key lives only in this page's memory.
 */
import { b64e, b64ud, b64ue, channelKeys, clientIdOf, concat, hkdf, hmacSha256, PairKeys, pairKey, rawPub, transcript, x25519Shared } from './e2ee'

export interface InviteLink {
  id: string
  secret: Uint8Array
  computerPub: Uint8Array
  deviceId: string
  computerName: string
  computerIsMac: boolean
  control: boolean
}

/** /app/join/<id> with the fragment: null if anything is missing or the wrong size. */
export function parseInvite(id: string, fragment: string): InviteLink | null {
  const q = new URLSearchParams(fragment.replace(/^#/, ''))
  try {
    const secret = b64ud(q.get('s') ?? '')
    const computerPub = b64ud(q.get('k') ?? '')
    const deviceId = q.get('d') ?? ''
    if (!/^[\w-]{8,64}$/.test(id) || secret.length !== 16 || computerPub.length !== 32 || !deviceId) return null
    return {
      id,
      secret,
      computerPub,
      deviceId,
      computerName: q.get('n') || 'the computer',
      computerIsMac: (q.get('o') ?? 'darwin') === 'darwin',
      control: q.get('c') === '1',
    }
  } catch {
    return null
  }
}

/** What the server checks (it keeps only the SHA-256): base64url(HKDF(secret, "guest token")). */
export const guestToken = async (secret: Uint8Array) => b64ue(await hkdf(secret, 'guest token'))

export interface GuestSession {
  link: InviteLink
  token: string
  keys: PairKeys
  clientId: string
  /** the guest.join payload: public key, name, and the proof only the link can make */
  join: { pub: string; name: string; mac: string }
}

/** A fresh key for this visit, the proof, and the channel keys with the computer. */
export async function startGuest(link: InviteLink, name: string): Promise<GuestSession> {
  const pair = (await crypto.subtle.generateKey({ name: 'X25519' }, false, ['deriveBits'])) as CryptoKeyPair
  const pub = await rawPub(pair.publicKey)
  const clientId = await clientIdOf(pub)
  const mac = await hmacSha256(link.secret, concat(new TextEncoder().encode('guest|'), transcript(link.id, link.computerPub, pub)))
  const shared = await x25519Shared(pair.privateKey, link.computerPub)
  const key = await pairKey(shared, link.secret, link.id, link.computerPub, pub)
  const keys = new PairKeys(await channelKeys(key), link.deviceId, clientId)
  key.fill(0)
  return {
    link,
    token: await guestToken(link.secret),
    keys,
    clientId,
    join: { pub: b64e(pub), name: name.trim().slice(0, 40), mac: b64e(mac) },
  }
}

export function guestSocketUrl(g: GuestSession): string {
  const u = new URL('/ws/guest', location.href)
  u.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  u.searchParams.set('invite', g.link.id)
  u.searchParams.set('token', g.token)
  return u.toString()
}

/** After a dropped connection: does the server still know this invite? False once it was stopped or expired. */
export async function inviteAlive(g: GuestSession): Promise<boolean> {
  try {
    const res = await fetch('/api/guest/livekit/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ invite: g.link.id, token: g.token }),
    })
    return res.ok || (res.status !== 404 && res.status !== 401 && res.status !== 403)
  } catch {
    return true // no network: can't tell, keep trying
  }
}

export async function guestLiveKitToken(g: GuestSession): Promise<{ url: string; token: string }> {
  const res = await fetch('/api/guest/livekit/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ invite: g.link.id, token: g.token }),
  })
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(body.error || `The invite has ended (${res.status}).`)
  return body
}
