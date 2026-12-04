import { afterEach, describe, expect, it, vi } from 'vitest'

function fakeStorage() {
  const m = new Map<string, string>()
  return {
    getItem: (k: string) => m.get(k) ?? null,
    setItem: (k: string, v: string) => void m.set(k, v),
    removeItem: (k: string) => void m.delete(k),
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('prefs', () => {
  it('defaults, saves and reads back; theme goes on <html>', async () => {
    vi.stubGlobal('localStorage', fakeStorage())
    vi.resetModules()
    const { prefs, applyTheme, _reload } = await import('./prefs')
    expect(prefs.get()).toEqual({ theme: 'system', notifications: true })
    let calls = 0
    prefs.subscribe(() => calls++)
    prefs.set({ theme: 'dark', notifications: false })
    expect(calls).toBe(1)
    _reload()
    expect(prefs.get()).toEqual({ theme: 'dark', notifications: false })
    const attrs = new Map<string, string>()
    const doc = {
      documentElement: {
        setAttribute: (k: string, v: string) => void attrs.set(k, v),
        removeAttribute: (k: string) => void attrs.delete(k),
      },
    } as unknown as Document
    applyTheme(doc)
    expect(attrs.get('data-theme')).toBe('dark')
    prefs.set({ theme: 'system' })
    applyTheme(doc)
    expect(attrs.has('data-theme')).toBe(false)
  })

  it('survives broken storage', async () => {
    vi.stubGlobal('localStorage', { getItem: () => '{bad json', setItem: () => { throw new Error('full') } })
    vi.resetModules()
    const { prefs } = await import('./prefs')
    expect(prefs.get().theme).toBe('system')
    expect(() => prefs.set({ theme: 'light' })).not.toThrow()
  })
})
