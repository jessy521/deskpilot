import { describe, expect, it } from 'vitest'
import { mergeComputers, osName, statusOf } from './computers'

const dev = (id: string, name: string, online: boolean, asleep = false) => ({ id, name, os: 'darwin', online, asleep })

describe('computers', () => {
  it('paired first, then online, then by name; pictures attached', () => {
    const rows = mergeComputers(
      [dev('a', 'Zed', false), dev('b', 'Alpha', true), dev('c', 'Beta', false, true), dev('d', 'Mac mini', true)],
      ['a', 'c', 'd'],
      new Map([['d', 'blob:x']]),
    )
    expect(rows.map((r) => r.id)).toEqual(['d', 'c', 'a', 'b'])
    expect(rows[0].thumb).toBe('blob:x')
    expect(rows.find((r) => r.id === 'b')?.paired).toBe(false)
  })

  it('status and OS names', () => {
    expect(statusOf({ online: true, asleep: true })).toBe('online')
    expect(statusOf({ online: false, asleep: true })).toBe('asleep')
    expect(statusOf({ online: false, asleep: false })).toBe('offline')
    expect([osName('darwin'), osName('windows'), osName('plan9')]).toEqual(['Mac', 'Windows', 'plan9'])
  })
})
