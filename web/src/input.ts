/**
 * Take-over input from a mouse and keyboard, turned into the events the computer understands
 * (desktop/deskpilot_agent/stream/control.py):
 *   {t:'move',x,y} {t:'click',x,y,b,n} {t:'down'|'up',x,y} {t:'scroll',dx,dy} {t:'text',s} {t:'key',k,mods}
 * x, y are 0..1 across the computer's screen. Pure functions here; Session wires them to the page.
 */

export interface Rect {
  left: number
  top: number
  width: number
  height: number
}

/** Where a point on the page falls on the computer's screen (0..1), given the video element's box and the
 * screen's aspect (the picture is letterboxed with object-fit: contain); null in the black bars. */
export function toFrame(px: number, py: number, box: Rect, screenW: number, screenH: number): { x: number; y: number } | null {
  if (box.width <= 0 || box.height <= 0 || screenW <= 0 || screenH <= 0) return null
  const scale = Math.min(box.width / screenW, box.height / screenH)
  const w = screenW * scale
  const h = screenH * scale
  const left = box.left + (box.width - w) / 2
  const top = box.top + (box.height - h) / 2
  const x = (px - left) / w
  const y = (py - top) / h
  if (x < 0 || x > 1 || y < 0 || y > 1) return null
  return { x: Math.round(x * 10000) / 10000, y: Math.round(y * 10000) / 10000 }
}

/** A press that moves less than this (CSS pixels) before release is a click, not a drag. */
export const DRAG_PX = 4

export const isDrag = (dx: number, dy: number) => Math.hypot(dx, dy) >= DRAG_PX

/** Wheel deltas in pixels (lines × 16, pages × 800), as the computer scrolls by pixels.
 * The computer takes the phone's convention, the direction the fingers moved (dy > 0: content moves down,
 * towards the top); a wheel event says where the page should go (deltaY > 0: scroll down), so the sign flips.
 * The browser has already applied the viewer's own "natural scrolling" setting. */
export function wheelPixels(e: { deltaX: number; deltaY: number; deltaMode: number }): { dx: number; dy: number } {
  const k = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 800 : 1
  return { dx: -Math.round(e.deltaX * k) || 0, dy: -Math.round(e.deltaY * k) || 0 }
}

/** Keys captured in full screen (Chrome and Edge's Keyboard Lock) so shortcuts reach the computer. Escape is
 * left out on purpose: it still leaves full screen, as everywhere else. */
export const LOCKED_KEYS = [
  'Tab', 'MetaLeft', 'MetaRight', 'AltLeft', 'AltRight', 'KeyW', 'KeyQ', 'KeyT', 'KeyN', 'Space', 'F4', 'Backquote',
]

/** Adds wheel deltas up between frames, so a fast trackpad sends one scroll per frame. */
export class ScrollSum {
  dx = 0
  dy = 0
  add(d: { dx: number; dy: number }) {
    this.dx += d.dx
    this.dy += d.dy
  }
  take(): { dx: number; dy: number } | null {
    if (!this.dx && !this.dy) return null
    const out = { dx: this.dx, dy: this.dy }
    this.dx = this.dy = 0
    return out
  }
}

export type Mod = 'cmd' | 'ctrl' | 'alt' | 'shift'

/** KeyboardEvent.key → the computer's key names (control.py KEYCODES and the Windows table). */
const NAMED: Record<string, string> = {
  Enter: 'enter',
  Tab: 'tab',
  ' ': 'space',
  Backspace: 'backspace',
  Escape: 'escape',
  Delete: 'delete',
  Home: 'home',
  End: 'end',
  PageUp: 'pageup',
  PageDown: 'pagedown',
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}
for (let i = 1; i <= 12; i++) NAMED[`F${i}`] = `f${i}`

/** KeyboardEvent.code for letters, digits and punctuation: the key's own name whatever the layout or Shift. */
function codeName(code: string): string | null {
  let m = code.match(/^Key([A-Z])$/)
  if (m) return m[1].toLowerCase()
  m = code.match(/^Digit(\d)$/)
  if (m) return m[1]
  const punct: Record<string, string> = {
    Minus: '-',
    Equal: '=',
    BracketLeft: '[',
    BracketRight: ']',
    Backslash: '\\',
    Semicolon: ';',
    Quote: "'",
    Comma: ',',
    Period: '.',
    Slash: '/',
    Backquote: '`',
  }
  return punct[code] ?? null
}

export interface KeyLike {
  key: string
  code: string
  ctrlKey: boolean
  metaKey: boolean
  altKey: boolean
  shiftKey: boolean
  isComposing?: boolean
}

export type KeyOut = { t: 'text'; s: string } | { t: 'key'; k: string; mods: Mod[] } | null

/**
 * One keydown → what to send. Printable characters without Ctrl/⌘ go as text (so accents, other layouts and
 * Shift work as typed). Shortcuts and special keys go as a key with modifiers, mapped for the target:
 *   viewer not a Mac → Mac target: Ctrl becomes ⌘ (Ctrl+C copies on the Mac)
 *   viewer a Mac → not-Mac target: ⌘ becomes Ctrl
 * unless `exact` ("Send keys exactly as pressed").
 */
export function keyEvent(e: KeyLike, viewerIsMac: boolean, targetIsMac: boolean, exact = false): KeyOut {
  if (e.isComposing || ['Shift', 'Control', 'Alt', 'Meta', 'CapsLock', 'Dead', 'Process'].includes(e.key)) return null
  const shortcut = e.ctrlKey || e.metaKey || (e.altKey && !viewerIsMac) // Option on a Mac types characters
  if (!shortcut && e.key.length === 1 && e.key !== ' ') return { t: 'text', s: e.key }
  const name = NAMED[e.key] ?? codeName(e.code)
  if (!name) return null
  const mods: Mod[] = []
  const map = (m: 'ctrl' | 'cmd'): Mod => {
    if (exact) return m
    if (!viewerIsMac && targetIsMac && m === 'ctrl') return 'cmd'
    if (viewerIsMac && !targetIsMac && m === 'cmd') return 'ctrl'
    return m
  }
  if (e.metaKey) mods.push(map('cmd'))
  if (e.ctrlKey) mods.push(map('ctrl'))
  if (e.altKey) mods.push('alt')
  if (e.shiftKey) mods.push('shift')
  return { t: 'key', k: name, mods: [...new Set(mods)] }
}

/** Shortcuts the browser keeps for itself outside full screen; offered as buttons. Per target OS. */
export function systemShortcuts(targetIsMac: boolean): { label: string; k: string; mods: Mod[] }[] {
  return targetIsMac
    ? [
        { label: '⌘Tab (switch apps)', k: 'tab', mods: ['cmd'] },
        { label: '⌘W (close window)', k: 'w', mods: ['cmd'] },
        { label: '⌘Q (quit app)', k: 'q', mods: ['cmd'] },
        { label: '⌘Space (Spotlight)', k: 'space', mods: ['cmd'] },
      ]
    : [
        { label: 'Alt+Tab (switch apps)', k: 'tab', mods: ['alt'] },
        { label: 'Ctrl+W (close tab)', k: 'w', mods: ['ctrl'] },
        { label: 'Alt+F4 (close window)', k: 'f4', mods: ['alt'] },
        { label: 'Ctrl+Alt+Del', k: 'delete', mods: ['ctrl', 'alt'] },
      ]
}

/** The viewer's own copy, cut and paste shortcuts (⌘ on a Mac, Ctrl elsewhere): during take-over they also
 * carry the clipboard across, like any remote desktop. */
export function clipboardShortcut(e: KeyLike, viewerIsMac: boolean): 'copy' | 'cut' | 'paste' | null {
  const mod = viewerIsMac ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey
  if (!mod || e.altKey) return null
  if (e.code === 'KeyC' && !e.shiftKey) return 'copy'
  if (e.code === 'KeyX' && !e.shiftKey) return 'cut'
  if (e.code === 'KeyV') return 'paste'
  return null
}

export const isMacPlatform = (platform: string) => /mac|iphone|ipad/i.test(platform)
