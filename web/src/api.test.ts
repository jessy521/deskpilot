import { afterEach, describe, expect, it, vi } from 'vitest'

function mockFetch(status: number, body: unknown) {
  const f = vi.fn(async () => new Response(body === undefined ? '' : JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', f)
  return f
}

async function fresh() {
  vi.resetModules()
  return import('./api')
}

afterEach(() => vi.unstubAllGlobals())

describe('api', () => {
  it('signs in and sends the token after', async () => {
    const api = await fresh()
    let f = mockFetch(200, { token: 'jwt-1', user: { email: 'a@b.co' } })
    await api.login(' a@b.co ', 'pw')
    expect(f).toHaveBeenCalledWith('/api/auth/login', expect.objectContaining({ method: 'POST' }))
    const sent = JSON.parse((f.mock.calls[0] as unknown as [string, RequestInit])[1].body as string)
    expect(sent).toEqual({ email: 'a@b.co', password: 'pw' })
    expect(api.auth.signedIn).toBe(true)
    f = mockFetch(200, [])
    await api.devices()
    const init = (f.mock.calls[0] as unknown as [string, RequestInit])[1]
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer jwt-1')
  })

  it('a 401 signs out', async () => {
    const api = await fresh()
    mockFetch(200, { token: 'jwt-1' })
    await api.login('a@b.co', 'pw')
    mockFetch(401, { error: 'expired' })
    await expect(api.devices()).rejects.toThrow('expired')
    expect(api.auth.signedIn).toBe(false)
  })

  it('a wrong password stays signed out with the server message', async () => {
    const api = await fresh()
    mockFetch(401, { error: 'wrong email or password' })
    await expect(api.login('a@b.co', 'x')).rejects.toThrow('wrong email or password')
    expect(api.auth.signedIn).toBe(false)
  })

  it('the claim sends the client as "phone" (the server field name)', async () => {
    const api = await fresh()
    const f = mockFetch(200, { device_id: 'd1', name: 'Mac', os: 'darwin' })
    await api.claimPairing('o1', 't1', { pub: 'p', name: 'Chrome on Windows', mac: 'm' })
    const body = JSON.parse((f.mock.calls[0] as unknown as [string, RequestInit])[1].body as string)
    expect(body).toEqual({ offer_id: 'o1', token: 't1', phone: { pub: 'p', name: 'Chrome on Windows', mac: 'm' } })
  })
})
