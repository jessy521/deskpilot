import { afterEach, describe, expect, it, vi } from 'vitest'
import { BrowseClient, BrowseError, breadcrumb, joinName, shortDate } from './browse'
import { FileTransfers } from './files'

function client() {
  const sent: { type: string; payload: Record<string, unknown> }[] = []
  const c = new BrowseClient((type, payload) => sent.push({ type, payload }))
  return { c, sent }
}

afterEach(() => vi.useRealTimers())

describe('BrowseClient', () => {
  it('matches replies by req, in any order', async () => {
    const { c, sent } = client()
    const a = c.list('/Users/j/Documents')
    const b = c.places()
    expect(sent.map((s) => s.type)).toEqual(['fs.list', 'fs.places'])
    expect(sent[0].payload.path).toBe('/Users/j/Documents')
    expect(c.handle('fs.places', { req: sent[1].payload.req, places: [{ name: 'Home', path: '/Users/j' }] })).toBe(true)
    expect(c.handle('fs.list', { req: 'someone-else' })).toBe(false)
    c.handle('fs.list', {
      req: sent[0].payload.req,
      path: '/Users/j/Documents',
      parent: '/Users/j',
      can: { read: true, write: false, delete: false },
      entries: [{ name: 'a.txt', dir: false, size: 3, mtime: 1 }],
      more: false,
    })
    expect(await b).toEqual([{ name: 'Home', path: '/Users/j' }])
    const l = await a
    expect(l.parent).toBe('/Users/j')
    expect(l.can).toEqual({ read: true, write: false, delete: false })
    expect(l.entries).toHaveLength(1)
  })

  it('a refusal becomes an error with the computer\u2019s words', async () => {
    const { c, sent } = client()
    const p = c.trash('/Users/j/a.txt')
    c.handle('fs.result', { req: sent[0].payload.req, ok: false, error: 'This browser may not delete them.' })
    await expect(p).rejects.toThrow('This browser may not delete them.')
    await expect(p).rejects.toBeInstanceOf(BrowseError)
  })

  it('gives up when the computer doesn\u2019t answer', async () => {
    vi.useFakeTimers()
    const { c } = client()
    const p = c.mkdir('/Users/j', 'New')
    vi.advanceTimersByTime(BrowseClient.timeoutMs + 1)
    await expect(p).rejects.toThrow('didn\u2019t answer')
  })
})

describe('helpers', () => {
  const places = [
    { name: 'Home', path: '/Users/j' },
    { name: 'Work', path: '/Users/j/Documents/Work' },
  ]
  it('breadcrumb starts at the closest place', () => {
    expect(breadcrumb('/Users/j/Documents/Work/Contracts', places).map((c) => c.name)).toEqual(['Work', 'Contracts'])
    expect(breadcrumb('/Users/j/Desktop', places)).toEqual([
      { name: 'Home', path: '/Users/j' },
      { name: 'Desktop', path: '/Users/j/Desktop' },
    ])
    expect(breadcrumb('C:\\Users\\j\\Music', [{ name: 'Home', path: 'C:\\Users\\j' }]).map((c) => c.path)).toEqual([
      'C:\\Users\\j',
      'C:\\Users\\j\\Music',
    ])
  })
  it('joinName uses the computer\u2019s separator', () => {
    expect(joinName('/Users/j', 'a')).toBe('/Users/j/a')
    expect(joinName('C:\\Users\\j', 'a')).toBe('C:\\Users\\j\\a')
  })
  it('shortDate', () => {
    const now = new Date(2026, 11, 9, 15, 0)
    expect(shortDate(new Date(2026, 11, 9, 9, 5).getTime() / 1000, now)).toMatch(/^Today /)
    expect(shortDate(new Date(2026, 10, 3).getTime() / 1000, now)).not.toMatch(/2026/)
    expect(shortDate(new Date(2024, 10, 3).getTime() / 1000, now)).toMatch(/2024/)
  })
})

describe('upload into a folder', () => {
  it('the offer names the folder', async () => {
    const sent: { type: string; payload: Record<string, unknown> }[] = []
    const t = new FileTransfers(
      (type, payload) => {
        sent.push({ type, payload })
        if (type === 'file.offer') queueMicrotask(() => t.handle('file.reject', { id: payload.id, error: 'no' }))
      },
      () => {},
      () => {},
    )
    await t.sendFile(Object.assign(new Blob(['hi']), { name: 'a.txt' }), '/Users/j/Documents')
    expect(sent[0].payload.dir).toBe('/Users/j/Documents')
    await t.sendFile(Object.assign(new Blob(['hi']), { name: 'a.txt' }))
    expect('dir' in sent[1].payload).toBe(false)
  })
})
