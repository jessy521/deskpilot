/**
 * This browser's keys, in IndexedDB. CryptoKeys are stored as they are (non-extractable): page script can use
 * them, but nothing can read the key bytes out.
 *
 *   identity            {priv: CryptoKey, pub: Uint8Array, id}   one X25519 key pair per browser profile
 *   computer:<device>   {keys: ChannelKeys, name}               one entry per paired computer
 *   thumb:<device>      Blob (JPEG)                             the last picture this browser saw of it
 */
import { type ChannelKeys, clientIdOf, rawPub, UnsupportedBrowser, x25519Supported } from './e2ee'

const DB = 'lapwing'
const STORE = 'keys'

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1)
    req.onupgradeneeded = () => req.result.createObjectStore(STORE)
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

async function tx<T>(mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open()
  try {
    return await new Promise<T>((resolve, reject) => {
      const req = run(db.transaction(STORE, mode).objectStore(STORE))
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => reject(req.error)
    })
  } finally {
    db.close()
  }
}

const get = <T>(key: string) => tx<T | undefined>('readonly', (s) => s.get(key))
const put = (key: string, value: unknown) => tx('readwrite', (s) => s.put(value, key))

export interface Identity {
  priv: CryptoKey
  pub: Uint8Array
  id: string
}

let cached: Identity | undefined

/** This browser's identity, made on first use. */
export async function identity(): Promise<Identity> {
  if (cached) return cached
  const found = await get<Identity>('identity')
  if (found) return (cached = found)
  if (!(await x25519Supported())) throw new UnsupportedBrowser()
  const pair = (await crypto.subtle.generateKey({ name: 'X25519' }, false, ['deriveBits'])) as CryptoKeyPair
  const pub = await rawPub(pair.publicKey)
  const made = { priv: pair.privateKey, pub, id: await clientIdOf(pub) }
  await put('identity', made)
  return (cached = made)
}

export interface Computer {
  keys: ChannelKeys
  name: string
}

export const computerKeys = (deviceId: string) => get<Computer>(`computer:${deviceId}`)
export const saveComputer = (deviceId: string, c: Computer) => put(`computer:${deviceId}`, c)
export async function forgetComputer(deviceId: string) {
  await tx('readwrite', (s) => s.delete(`computer:${deviceId}`))
  await tx('readwrite', (s) => s.delete(`thumb:${deviceId}`))
}

/** The last picture of a computer this browser saw (kept here only, never sent anywhere). */
export const thumb = (deviceId: string) => get<Blob>(`thumb:${deviceId}`)
export const saveThumb = (deviceId: string, jpeg: Blob) => put(`thumb:${deviceId}`, jpeg)

/** Every computer this browser has keys for. */
export async function pairedIds(): Promise<string[]> {
  const keys = await tx<IDBValidKey[]>('readonly', (s) => s.getAllKeys())
  return keys.map(String).filter((k) => k.startsWith('computer:')).map((k) => k.slice('computer:'.length))
}

/** Signing out with "forget this browser": every key, including the identity. */
export async function forgetEverything(): Promise<void> {
  cached = undefined
  await tx('readwrite', (s) => s.clear())
}
