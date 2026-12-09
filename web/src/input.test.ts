import { describe, expect, it } from 'vitest'
import { clipboardShortcut, isDrag, type KeyLike, keyEvent, ScrollSum, toFrame, wheelPixels } from './input'

describe('toFrame', () => {
  const box = { left: 0, top: 0, width: 1000, height: 500 }
  it('maps a 16:10 screen pillarboxed in a 2:1 box', () => {
    // picture is 800 x 500, centred: 100 px bars left and right
    expect(toFrame(100, 0, box, 1600, 1000)).toEqual({ x: 0, y: 0 })
    expect(toFrame(500, 250, box, 1600, 1000)).toEqual({ x: 0.5, y: 0.5 })
    expect(toFrame(900, 500, box, 1600, 1000)).toEqual({ x: 1, y: 1 })
    expect(toFrame(50, 250, box, 1600, 1000)).toBeNull() // in the bar
  })
  it('maps a letterboxed picture (bars top and bottom) and an offset box', () => {
    const tall = { left: 20, top: 40, width: 400, height: 400 }
    // 16:9 picture is 400 x 225, top bar 87.5 px
    expect(toFrame(220, 240, tall, 1920, 1080)).toEqual({ x: 0.5, y: 0.5 })
    expect(toFrame(220, 60, tall, 1920, 1080)).toBeNull()
  })
  it('nothing to map without a size', () => {
    expect(toFrame(1, 1, { left: 0, top: 0, width: 0, height: 0 }, 16, 10)).toBeNull()
  })
})

describe('mouse', () => {
  it('click vs drag', () => {
    expect(isDrag(2, 2)).toBe(false)
    expect(isDrag(3, 3)).toBe(true)
  })
  it('wheel in pixels and summed per frame', () => {
    // scrolling the page down (deltaY > 0) moves the content up: negative, like fingers moving up on the phone
    expect(wheelPixels({ deltaX: 0, deltaY: 3, deltaMode: 1 })).toEqual({ dx: 0, dy: -48 })
    expect(wheelPixels({ deltaX: 1.6, deltaY: -10.2, deltaMode: 0 })).toEqual({ dx: -2, dy: 10 })
    const s = new ScrollSum()
    s.add({ dx: 0, dy: 10 })
    s.add({ dx: 1, dy: 15 })
    expect(s.take()).toEqual({ dx: 1, dy: 25 })
    expect(s.take()).toBeNull()
  })
})

const k = (key: string, code: string, m: Partial<KeyLike> = {}): KeyLike => ({
  key,
  code,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  ...m,
})

describe('keyEvent', () => {
  it('typing goes as text, special keys as keys', () => {
    expect(keyEvent(k('a', 'KeyA'), false, true)).toEqual({ t: 'text', s: 'a' })
    expect(keyEvent(k('A', 'KeyA', { shiftKey: true }), false, true)).toEqual({ t: 'text', s: 'A' })
    expect(keyEvent(k('é', 'KeyE'), true, true)).toEqual({ t: 'text', s: 'é' })
    expect(keyEvent(k('Enter', 'Enter'), false, true)).toEqual({ t: 'key', k: 'enter', mods: [] })
    expect(keyEvent(k(' ', 'Space'), false, true)).toEqual({ t: 'key', k: 'space', mods: [] })
    expect(keyEvent(k('F5', 'F5'), false, false)).toEqual({ t: 'key', k: 'f5', mods: [] })
    expect(keyEvent(k('ArrowLeft', 'ArrowLeft', { shiftKey: true }), true, true)).toEqual({ t: 'key', k: 'left', mods: ['shift'] })
    expect(keyEvent(k('Shift', 'ShiftLeft', { shiftKey: true }), true, true)).toBeNull()
  })

  it('Windows → Mac: Ctrl+C becomes ⌘C', () => {
    expect(keyEvent(k('c', 'KeyC', { ctrlKey: true }), false, true)).toEqual({ t: 'key', k: 'c', mods: ['cmd'] })
  })
  it('Mac → Windows: ⌘V becomes Ctrl+V', () => {
    expect(keyEvent(k('v', 'KeyV', { metaKey: true }), true, false)).toEqual({ t: 'key', k: 'v', mods: ['ctrl'] })
  })
  it('Mac → Mac and Windows → Windows: unchanged', () => {
    expect(keyEvent(k('c', 'KeyC', { metaKey: true }), true, true)).toEqual({ t: 'key', k: 'c', mods: ['cmd'] })
    expect(keyEvent(k('c', 'KeyC', { ctrlKey: true }), false, false)).toEqual({ t: 'key', k: 'c', mods: ['ctrl'] })
  })
  it('exact: as pressed', () => {
    expect(keyEvent(k('c', 'KeyC', { ctrlKey: true }), false, true, true)).toEqual({ t: 'key', k: 'c', mods: ['ctrl'] })
  })
  it('Alt on Windows is a shortcut; Option on a Mac types', () => {
    expect(keyEvent(k('F4', 'F4', { altKey: true }), false, false)).toEqual({ t: 'key', k: 'f4', mods: ['alt'] })
    expect(keyEvent(k('ø', 'KeyO', { altKey: true }), true, true)).toEqual({ t: 'text', s: 'ø' })
  })
  it('shortcut letters come from the key position, so Shift and layouts don’t change them', () => {
    expect(keyEvent(k('Z', 'KeyZ', { metaKey: true, shiftKey: true }), true, true)).toEqual({ t: 'key', k: 'z', mods: ['cmd', 'shift'] })
    expect(keyEvent(k('1', 'Digit1', { ctrlKey: true }), false, false)).toEqual({ t: 'key', k: '1', mods: ['ctrl'] })
  })
})

describe('clipboardShortcut', () => {
  it('the viewer\u2019s own copy, cut and paste', () => {
    expect(clipboardShortcut(k('c', 'KeyC', { ctrlKey: true }), false)).toBe('copy')
    expect(clipboardShortcut(k('x', 'KeyX', { ctrlKey: true }), false)).toBe('cut')
    expect(clipboardShortcut(k('v', 'KeyV', { ctrlKey: true }), false)).toBe('paste')
    expect(clipboardShortcut(k('V', 'KeyV', { ctrlKey: true, shiftKey: true }), false)).toBe('paste')
    expect(clipboardShortcut(k('v', 'KeyV', { metaKey: true }), true)).toBe('paste')
    expect(clipboardShortcut(k('c', 'KeyC', { ctrlKey: true }), true)).toBeNull() // Ctrl+C on a Mac isn't copy
    expect(clipboardShortcut(k('c', 'KeyC', { ctrlKey: true, shiftKey: true }), false)).toBeNull()
    expect(clipboardShortcut(k('c', 'KeyC'), false)).toBeNull()
  })
})

describe('toFrame at actual size', () => {
  it('maps through a scrolled, larger-than-window video', () => {
    // a 1920x1200 picture at 1:1, scrolled 600 px right and 300 px down: its box starts off-screen
    const box = { left: -600, top: -300, width: 1920, height: 1200 }
    expect(toFrame(360, 300, box, 1920, 1200)).toEqual({ x: 0.5, y: 0.5 })
    expect(toFrame(-600, -300, box, 1920, 1200)).toEqual({ x: 0, y: 0 })
  })
})
