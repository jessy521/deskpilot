/**
 * Pairing this browser with a computer, from the link its Lapwing panel shows (Devices → Pair a browser…):
 *   https://<server>/app/pair#v=1&u=<server>&o=<offer>&t=<claim token>&x=<secret>&k=<computer key>&n=<name>
 * Everything after # stays in the browser: the secret and the computer's key never reach the server.
 * Same protocol as the phone (mobile/lib/core/pairing.dart).
 */
import { claimPairing, type IntroAnswer } from './api'
import { b64e, b64ud, b64ue, channelKeys, claimMac, introMac, pairKey, x25519Shared } from './e2ee'
import { identity, saveComputer } from './store'

export interface PairingLink {
  server: string
  offerId: string
  claimToken: string
  secret: Uint8Array
  laptopPub: Uint8Array
  laptopName: string
}

/** The link's fields (from a fragment, or a whole scanned link); null if it isn't a valid pairing link. */
export function parsePairing(raw: string): PairingLink | null {
  let fields = raw.trim()
  const hash = fields.indexOf('#')
  if (hash >= 0) fields = fields.slice(hash + 1)
  else if (/^[a-z]+:/i.test(fields)) return null // a link without the pairing part
  const q = new URLSearchParams(fields)
  try {
    const secret = b64ud(q.get('x') ?? '')
    const laptopPub = b64ud(q.get('k') ?? '')
    const offerId = q.get('o') ?? ''
    const claimToken = q.get('t') ?? ''
    if (q.get('v') !== '1' || secret.length !== 16 || laptopPub.length !== 32 || !offerId || !claimToken) return null
    return { server: q.get('u') ?? '', offerId, claimToken, secret, laptopPub, laptopName: q.get('n') || 'Computer' }
  } catch {
    return null
  }
}

const norm = (u: string) => u.replace(/\/+$/, '').toLowerCase()

/** Addresses of the one public Lapwing server: computers paired before the move to lapwing.club still have the
 * old ones saved, so their pairing links name those. All of them reach the same server and accounts. */
export const SERVER_ALIASES = [['https://lapwing.club', 'https://deskpilot.duckdns.org', 'https://34-67-100-8.sslip.io']]

function canonical(u: string): string {
  const n = norm(u)
  return SERVER_ALIASES.find((group) => group.includes(n))?.[0] ?? n
}

/** The link is for the server this page came from (a computer on another server can't be paired here). */
export const sameServer = (link: PairingLink, origin: string) => !link.server || canonical(link.server) === canonical(origin)

/** A scanned code is a browser pairing link for this server: then the pairing fields, else null. */
export function scannedPairing(raw: string, origin: string): string | null {
  let url: URL
  try {
    url = new URL(raw.trim())
  } catch {
    return null
  }
  const link = parsePairing(raw)
  if (!link || !url.pathname.endsWith('/app/pair') || canonical(url.origin) !== canonical(origin)) return null
  if (!sameServer(link, origin)) return null
  return url.hash
}

/** "Chrome on Windows", shown on the computer's Devices page. */
export function browserName(ua: string = navigator.userAgent): string {
  const browser = /Edg\//.test(ua)
    ? 'Edge'
    : /Firefox\/|FxiOS\//.test(ua)
      ? 'Firefox'
      : /Chrome\/|CriOS\//.test(ua)
        ? 'Chrome'
        : /Safari\//.test(ua)
          ? 'Safari'
          : /iPhone|iPad/.test(ua)
            ? 'Lapwing' // from the Home Screen: its own window, not named as Safari
            : 'Browser'
  // iPhones first: their name says "like Mac OS X"
  const os = /iPhone/.test(ua)
    ? 'iPhone'
    : /iPad/.test(ua)
      ? 'iPad'
      : /Windows/.test(ua)
        ? 'Windows'
        : /Mac OS X|Macintosh/.test(ua)
          ? 'Mac'
          : /Android/.test(ua)
            ? 'Android'
            : /Linux/.test(ua)
              ? 'Linux'
              : ''
  return os ? `${browser} on ${os}` : browser
}

/** Claims the offer for the signed-in account and keeps the channel keys. Returns the computer's id. */
export async function pairWith(link: PairingLink): Promise<{ deviceId: string; name: string }> {
  // in development the page runs locally against the server in LAPWING_SERVER (vite.config.ts)
  const origin = (import.meta.env.DEV && import.meta.env.VITE_LAPWING_SERVER) || location.origin
  if (!sameServer(link, origin)) {
    throw new Error(`That computer uses a different Lapwing server (${link.server}).`)
  }
  const me = await identity()
  const mac = await claimMac(link.secret, link.offerId, link.laptopPub, me.pub)
  const res = await claimPairing(link.offerId, link.claimToken, { pub: b64e(me.pub), name: browserName(), mac: b64e(mac) })
  const shared = await x25519Shared(me.priv, link.laptopPub)
  const key = await pairKey(shared, link.secret, link.offerId, link.laptopPub, me.pub)
  await saveComputer(res.device_id, { keys: await channelKeys(key), name: res.name || link.laptopName })
  key.fill(0)
  return { deviceId: res.device_id, name: res.name || link.laptopName }
}

// ---- pairing with the phone (docs/superpowers/specs/2026-12-09-pair-browser-with-phone-design.md) ----

/** What this browser's QR says: the mailbox, this browser's public key, a fresh secret and its name. */
export function introLink(server: string, requestId: string, pub: Uint8Array, secret: Uint8Array, name: string): string {
  const q = new URLSearchParams({ v: '1', u: server, r: requestId, k: b64ue(pub), x: b64ue(secret), n: name })
  return `lapwing://add-browser?${q.toString()}`
}

const equal = (a: Uint8Array, b: Uint8Array) => a.length === b.length && a.every((v, i) => v === b[i])

/** A computer's answer: checks its proof (only something that had this QR's secret can make it), then keeps the
 * channel keys exactly as pairing at the computer does. Throws if the proof doesn't check out. */
export async function acceptIntro(answer: IntroAnswer, requestId: string, secret: Uint8Array): Promise<string> {
  const me = await identity()
  let laptopPub: Uint8Array
  let mac: Uint8Array
  try {
    laptopPub = b64ud(answer.laptop_pub)
    mac = b64ud(answer.mac)
  } catch {
    throw new Error('bad answer')
  }
  if (laptopPub.length !== 32 || !equal(mac, await introMac(secret, requestId, laptopPub, me.pub))) {
    throw new Error(`${answer.name || 'A computer'}’s answer didn’t check out, so it was ignored.`)
  }
  const shared = await x25519Shared(me.priv, laptopPub)
  const key = await pairKey(shared, secret, requestId, laptopPub, me.pub)
  const name = answer.name || 'Computer'
  await saveComputer(answer.device_id, { keys: await channelKeys(key), name })
  key.fill(0)
  return name
}
