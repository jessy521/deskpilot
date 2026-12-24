import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { isIOS, isPhoneSize } from './device'
import { FIT, fitted, LONG_PRESS_MS, SENTINEL, TouchControl, typedDiff, typedEvents, type View } from './touch'

function rig({ controlling = true, locked = true } = {}) {
  const sent: Record<string, unknown>[] = []
  let view: View = FIT
  const opts = { controlling, locked, size: 1 }
  const t = new TouchControl({
    send: (e) => sent.push(e),
    box: () => ({ left: 100, top: 0, width: 800 * opts.size, height: 500 * opts.size }), // a 16:10 screen in a 1000 x 500 area
    screenW: () => 1600,
    controlling: () => opts.controlling,
    zoomLocked: () => opts.locked,
    onView: (v) => (view = v),
  })
  return { t, sent, opts, view: () => view }
}

beforeEach(() => void vi.useFakeTimers())
afterEach(() => void vi.useRealTimers())

describe('one finger', () => {
  it('a tap clicks, and a quick second one double-clicks', () => {
    const { t, sent } = rig()
    t.start(1, { x: 500, y: 250 })
    t.end(1, { x: 500, y: 250 }, 1000)
    t.start(1, { x: 505, y: 250 })
    t.end(1, { x: 505, y: 250 }, 1200)
    t.start(1, { x: 505, y: 250 })
    t.end(1, { x: 505, y: 250 }, 1300) // a third one starts over
    expect(sent.map((e) => e.n)).toEqual([1, 2, 1])
    expect(sent[0]).toEqual({ t: 'click', x: 0.5, y: 0.5, b: 'left', n: 1 })
  })
  it('a long press right-clicks once, with no click on release or drag afterwards', () => {
    const { t, sent } = rig()
    t.start(1, { x: 500, y: 250 })
    vi.advanceTimersByTime(LONG_PRESS_MS)
    t.move(1, { x: 600, y: 250 }, 700)
    t.end(1, { x: 600, y: 250 }, 800)
    expect(sent).toEqual([{ t: 'click', x: 0.5, y: 0.5, b: 'right', n: 1 }])
  })
  it('a drag holds the button from where it began', () => {
    const { t, sent } = rig()
    t.start(1, { x: 500, y: 250 })
    t.move(1, { x: 504, y: 250 }, 10) // still a tap
    expect(sent).toEqual([])
    t.move(1, { x: 580, y: 250 }, 30)
    t.end(1, { x: 580, y: 250 }, 50)
    expect(sent).toEqual([
      { t: 'down', x: 0.5, y: 0.5 },
      { t: 'move', x: 0.6, y: 0.5 },
      { t: 'up', x: 0.6, y: 0.5 },
    ])
  })
  it('ignores the black bars, but forgives a near miss at the edge', () => {
    const { t, sent } = rig()
    t.start(1, { x: 20, y: 250 })
    t.end(1, { x: 20, y: 250 }, 0)
    expect(sent).toEqual([])
    t.start(1, { x: 90, y: 250 })
    t.end(1, { x: 90, y: 250 }, 1000)
    expect(sent).toEqual([{ t: 'click', x: 0, y: 0.5, b: 'left', n: 1 }])
  })
  it('sends nothing when only watching, or when the system takes the touch', () => {
    const { t, sent, opts } = rig({ controlling: false })
    t.start(1, { x: 500, y: 250 })
    t.end(1, { x: 500, y: 250 }, 0)
    opts.controlling = true
    t.start(1, { x: 500, y: 250 })
    t.end(1, { x: 500, y: 250 }, 1000, true)
    expect(sent).toEqual([])
  })
  it('lets go of the mouse button when the view closes mid-drag', () => {
    const { t, sent } = rig()
    t.start(1, { x: 500, y: 250 })
    t.move(1, { x: 580, y: 250 }, 30)
    t.release()
    expect(sent.at(-1)).toEqual({ t: 'up', x: 0.6, y: 0.5 })
  })
})

describe('two fingers', () => {
  const both = (t: TouchControl, a: [number, number], b: [number, number]) => {
    t.move(1, { x: a[0], y: a[1] }, 0)
    t.move(2, { x: b[0], y: b[1] }, 0)
  }
  it('scroll in the computer’s pixels, following the fingers; no click on release', () => {
    const { t, sent } = rig()
    t.start(1, { x: 400, y: 300 })
    t.start(2, { x: 500, y: 300 })
    both(t, [400, 260], [500, 260])
    t.end(1, { x: 400, y: 260 }, 10)
    t.end(2, { x: 500, y: 260 }, 10)
    expect(sent.every((e) => e.t === 'scroll')).toBe(true)
    expect(sent.reduce((n, e) => n + (e.dy as number), 0)).toBe(-80) // 40 px at 1600/800
  })
  it('a second finger ends a drag', () => {
    const { t, sent } = rig()
    t.start(1, { x: 500, y: 250 })
    t.move(1, { x: 580, y: 250 }, 30)
    t.start(2, { x: 600, y: 300 })
    expect(sent.at(-1)?.t).toBe('up')
  })
  it('pinch zooms only when unlocked, and taps then land where they look', () => {
    const { t, sent, opts, view } = rig()
    const pinch = () => {
      t.start(1, { x: 450, y: 250 })
      t.start(2, { x: 550, y: 250 })
      both(t, [400, 250], [600, 250])
      t.end(1, { x: 400, y: 250 }, 0)
      t.end(2, { x: 600, y: 250 }, 0)
    }
    pinch()
    expect(view()).toEqual(FIT)
    opts.locked = false
    pinch()
    expect(view()).toEqual({ scale: 2, x: -400, y: -250 }) // about the centre
    t.start(1, { x: 700, y: 250 })
    t.end(1, { x: 700, y: 250 }, 1000)
    expect(sent.at(-1)).toMatchObject({ t: 'click', x: 0.625, y: 0.5 })
    opts.size = 0.5 // turned upright: the same spot stays in view
    t.resized()
    expect(view()).toEqual({ scale: 2, x: -200, y: -125 })
    t.fit()
    expect(view()).toEqual(FIT)
  })
  it('a zoomed view pans with one finger when only watching, and stays covering its box', () => {
    const { t, opts, view } = rig({ locked: false })
    t.start(1, { x: 450, y: 250 })
    t.start(2, { x: 550, y: 250 })
    both(t, [400, 250], [600, 250])
    t.end(1, { x: 400, y: 250 }, 0)
    t.end(2, { x: 600, y: 250 }, 0)
    opts.controlling = false
    t.start(1, { x: 500, y: 250 })
    t.move(1, { x: 3000, y: 250 }, 0)
    expect(view()).toEqual({ scale: 2, x: 0, y: -250 })
  })
})

describe('typing', () => {
  const type = (before: string, after: string) => typedEvents(typedDiff(before, after), [])
  it('letters, Return and Backspace on an empty box', () => {
    expect(type(SENTINEL, `${SENTINEL}h`)).toEqual([{ t: 'text', s: 'h' }])
    expect(type(SENTINEL, `${SENTINEL}ls\n`)).toEqual([{ t: 'text', s: 'ls' }, { t: 'key', k: 'enter', mods: [] }])
    expect(type(SENTINEL, SENTINEL.slice(1))).toEqual([{ t: 'key', k: 'backspace', mods: [] }])
  })
  it('a word replaced by the keyboard is deleted and typed again', () => {
    expect(typedDiff(`${SENTINEL}teh`, `${SENTINEL}the `)).toEqual({ back: 2, text: 'he ' })
    expect(typedDiff(`${SENTINEL}a😀`, `${SENTINEL}a`)).toEqual({ back: 1, text: '' })
  })
  it('a held modifier applies to the next key only', () => {
    expect(typedEvents({ back: 0, text: 'Cd' }, ['cmd'])).toEqual([{ t: 'key', k: 'c', mods: ['cmd'] }, { t: 'text', s: 'd' }])
    expect(typedEvents({ back: 0, text: ' ' }, ['cmd'])).toEqual([{ t: 'key', k: 'space', mods: ['cmd'] }])
  })
})

describe('layout', () => {
  it('fits the picture like object-fit: contain', () => {
    expect(fitted(1000, 500, 1600, 1000)).toEqual({ left: 100, top: 0, width: 800, height: 500 })
    expect(fitted(0, 500, 1600, 1000).width).toBe(0)
  })
  it('phones either way up, not tablets or narrow desktop windows', () => {
    expect(isPhoneSize({ width: 393, height: 852, touch: true })).toBe(true)
    expect(isPhoneSize({ width: 852, height: 393, touch: true })).toBe(true)
    expect(isPhoneSize({ width: 820, height: 1180, touch: true })).toBe(false)
    expect(isPhoneSize({ width: 500, height: 800, touch: false })).toBe(false)
  })
  it('knows an iPad that says it is a Mac', () => {
    expect(isIOS('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari', 'MacIntel', 5)).toBe(true)
    expect(isIOS('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari', 'MacIntel', 0)).toBe(false)
  })
})
