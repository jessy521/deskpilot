import { describe, expect, it } from 'vitest'
import { canAsk, firstLine, markTitle, shouldNotify } from './notify'

const c = (over: Partial<Parameters<typeof shouldNotify>[0]> = {}) => ({
  hidden: true,
  focused: false,
  enabled: true,
  permission: 'granted' as const,
  ...over,
})

describe('notifications', () => {
  it('only when the page isn’t in view, they’re on, and allowed', () => {
    expect(shouldNotify(c())).toBe(true)
    expect(shouldNotify(c({ hidden: false, focused: false }))).toBe(true) // visible but another window has focus
    expect(shouldNotify(c({ hidden: false, focused: true }))).toBe(false) // looking at it
    expect(shouldNotify(c({ enabled: false }))).toBe(false)
    expect(shouldNotify(c({ permission: 'denied' }))).toBe(false)
    expect(shouldNotify(c({ permission: 'default' }))).toBe(false)
  })

  it('asks only once, and only when on', () => {
    expect(canAsk({ enabled: true, permission: 'default' })).toBe(true)
    expect(canAsk({ enabled: true, permission: 'denied' })).toBe(false)
    expect(canAsk({ enabled: false, permission: 'default' })).toBe(false)
  })

  it('first line of an answer, without Markdown marks, shortened', () => {
    expect(firstLine('\n**Done.** Zipped 12 files\nmore')).toBe('Done. Zipped 12 files')
    expect(firstLine('x'.repeat(200), 20)).toHaveLength(20)
  })

  it('the tab title mark goes on and off once', () => {
    const doc = { title: 'Lapwing' }
    markTitle(true, doc)
    markTitle(true, doc)
    expect(doc.title).toBe('● Lapwing')
    markTitle(false, doc)
    expect(doc.title).toBe('Lapwing')
  })
})
