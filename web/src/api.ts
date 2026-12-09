/** The Lapwing server's REST API (same calls as mobile/lib/core/api_client.dart). Same origin as this page. */

export interface Device {
  id: string
  name: string
  os: string
  online: boolean
  asleep: boolean
  since?: number
  wake_at?: number
}

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

const TOKEN = 'lapwing.token'
const EMAIL = 'lapwing.email'

function stored(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function store(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    /* private mode: signed in for this tab only */
  }
}

type Listener = () => void
const listeners = new Set<Listener>()
let token = stored(TOKEN)
let email = stored(EMAIL)

export const auth = {
  get token() {
    return token
  },
  get email() {
    return email
  },
  get signedIn() {
    return token !== null
  },
  subscribe(l: Listener) {
    listeners.add(l)
    return () => listeners.delete(l)
  },
}

function setSession(t: string | null, mail: string | null) {
  token = t
  email = mail
  store(TOKEN, t)
  store(EMAIL, mail)
  listeners.forEach((l) => l())
}

export const signOut = () => setSession(null, null)

async function call<T>(method: string, path: string, body?: unknown, withAuth = true): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (withAuth && token) headers.Authorization = `Bearer ${token}`
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  if (res.status === 401 && withAuth) signOut()
  const text = await res.text()
  let data: unknown = undefined
  try {
    data = text ? JSON.parse(text) : undefined
  } catch {
    /* not JSON */
  }
  if (!res.ok) {
    const msg = (data as { error?: string } | undefined)?.error ?? `Request failed (${res.status})`
    throw new ApiError(res.status, msg)
  }
  return data as T
}

interface SignedIn {
  token: string
  user?: { email?: string }
}

async function signIn(path: string, mail: string, password: string) {
  const r = await call<SignedIn>('POST', path, { email: mail.trim(), password }, false)
  setSession(r.token, r.user?.email ?? mail.trim())
}

export const login = (mail: string, password: string) => signIn('/api/auth/login', mail, password)
export const register = (mail: string, password: string) => signIn('/api/auth/register', mail, password)

export const devices = () => call<Device[]>('GET', '/api/devices')

/** Renames a computer on the account (everyone paired with it sees the new name). */
export const renameDevice = (id: string, name: string) =>
  call<{ id: string; name: string }>('PATCH', `/api/devices/${encodeURIComponent(id)}`, { name })

/** Claims a computer's pairing offer for this account. */
export const claimPairing = (offerId: string, claimToken: string, client: { pub: string; name: string; mac: string }) =>
  call<{ device_id: string; name: string; os: string }>('POST', '/api/pairing/claim', {
    offer_id: offerId,
    token: claimToken,
    phone: client,
  })

/** One computer's answer to this browser's "pair with my phone" code (relayed as-is by the server). */
export interface IntroAnswer {
  device_id: string
  name: string
  laptop_pub: string
  mac: string
}

/** A mailbox for the computers the phone adds this browser to (10 minutes). */
export const createIntro = () => call<{ id: string; expires_at: number }>('POST', '/api/pairing/requests')

/** The answers after the first `after`; waits up to 25 s for one. A 404 means the code has expired. */
export const waitIntro = (id: string, after: number) =>
  call<{ answers: IntroAnswer[]; expires_at: number }>('GET', `/api/pairing/requests/${encodeURIComponent(id)}?after=${after}`)

/** {url, token, room} for watching a computer's screen. */
export const liveKitToken = (deviceId: string) =>
  call<{ url: string; token: string; room: string }>('POST', '/api/livekit/token', { device_id: deviceId })

/** The control channel's address for one computer. */
export function socketUrl(deviceId: string): string {
  const u = new URL('/ws/phone', location.href)
  u.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  u.searchParams.set('device_id', deviceId)
  u.searchParams.set('token', token ?? '')
  return u.toString()
}
