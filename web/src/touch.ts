/**
 * Take-over by touch, the same as the phone app (mobile/lib/features/screen/control_screen.dart):
 *   controlling: tap = click · quick second tap = double-click · long press = right-click
 *                one-finger drag = mouse drag · two-finger drag = scroll
 *   zoom (only when unlocked with the lock button): pinch = zoom, two-finger drag = pan the view
 *   not controlling: view only; a one-finger drag pans a zoomed view
 * And typing with the on-screen keyboard. No DOM here: Session passes points in and draws the view.
 */
import type { Mod, Rect } from './input'

export interface View {
  scale: number
  x: number
  y: number
}
export const FIT: View = { scale: 1, x: 0, y: 0 }

interface Pt {
  x: number
  y: number
}

export const LONG_PRESS_MS = 550
const DOUBLE_TAP_MS = 350
const DOUBLE_TAP_PX = 30
const MOVE_PX = 8
const TWO_FINGER_PX = 10
const MAX_ZOOM = 5
/** A touch may start this far outside the picture (fingers miss edges); further out is the black bar. */
const EDGE_PX = 24

/** The picture inside its area at scale 1 (as object-fit: contain draws it). */
export function fitted(areaW: number, areaH: number, screenW: number, screenH: number): Rect {
  if (areaW <= 0 || areaH <= 0 || screenW <= 0 || screenH <= 0) return { left: 0, top: 0, width: 0, height: 0 }
  const k = Math.min(areaW / screenW, areaH / screenH)
  const width = screenW * k
  const height = screenH * k
  return { left: (areaW - width) / 2, top: (areaH - height) / 2, width, height }
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))
/** Four decimals, and never -0. */
const round4 = (v: number) => Math.round(v * 10000) / 10000 + 0

/** Keeps a zoomed picture covering its box. */
export const clampView = (v: View, box: Rect): View => ({
  scale: v.scale,
  x: clamp(v.x, box.width * (1 - v.scale), 0) + 0,
  y: clamp(v.y, box.height * (1 - v.scale), 0) + 0,
})

export interface TouchHost {
  send(event: Record<string, unknown>, reliable?: boolean): void
  /** the picture's box at scale 1, and the computer screen's width in its own pixels */
  box(): Rect
  screenW(): number
  controlling(): boolean
  zoomLocked(): boolean
  onView(v: View): void
}

export class TouchControl {
  view: View = FIT
  private host: TouchHost
  private points = new Map<number, Pt>()
  private down: Pt | null = null
  private moved = false
  private dragging = false
  private consumed = false
  private outside = false
  private two = false
  private mode: 'undecided' | 'zoom' | 'scroll' | 'pan' = 'undecided'
  private long: ReturnType<typeof setTimeout> | undefined
  private lastTap = { at: -Infinity, x: 0, y: 0 }
  private lastMove = -Infinity
  private c0: Pt = { x: 0, y: 0 }
  private last: Pt = { x: 0, y: 0 }
  private d0 = 1
  private v0: View = FIT
  private boxW = 0 // the picture's width the view was set for

  constructor(host: TouchHost) {
    this.host = host
  }

  /** 0..1 across the computer's screen, kept inside it. */
  private norm(p: Pt) {
    const b = this.host.box()
    if (!b.width || !b.height) return { x: 0, y: 0 }
    return {
      x: round4(clamp((p.x - b.left - this.view.x) / this.view.scale / b.width, 0, 1)),
      y: round4(clamp((p.y - b.top - this.view.y) / this.view.scale / b.height, 0, 1)),
    }
  }

  private inBars(p: Pt) {
    const b = this.host.box()
    return p.x < b.left - EDGE_PX || p.y < b.top - EDGE_PX || p.x > b.left + b.width + EDGE_PX || p.y > b.top + b.height + EDGE_PX
  }

  private setView(v: View) {
    this.boxW = this.host.box().width
    this.view = clampView(v, this.host.box())
    this.host.onView(this.view)
  }

  fit() {
    this.view = FIT
    this.host.onView(FIT)
  }

  /** The picture's box changed (rotated, keyboard up): keep showing the same part of it. */
  resized() {
    if (this.view.scale <= 1) return
    const k = this.boxW ? this.host.box().width / this.boxW : 1
    this.setView({ ...this.view, x: this.view.x * k, y: this.view.y * k })
  }

  start(id: number, p: Pt) {
    this.points.set(id, p)
    if (this.points.size === 1) {
      this.down = p
      this.moved = this.dragging = this.consumed = false
      this.outside = this.inBars(p)
      clearTimeout(this.long)
      this.long = setTimeout(() => {
        if (this.points.size !== 1 || this.moved || this.outside || !this.down || !this.host.controlling()) return
        this.consumed = true
        this.host.send({ t: 'click', ...this.norm(this.down), b: 'right', n: 1 })
      }, LONG_PRESS_MS)
    } else if (this.points.size === 2) {
      clearTimeout(this.long)
      if (this.dragging) {
        this.host.send({ t: 'up', ...this.norm([...this.points.values()][0]) })
        this.dragging = false
      }
      this.two = true
      this.mode = 'undecided'
      this.c0 = this.last = this.centre()
      this.d0 = Math.max(this.spread(), 1)
      this.v0 = this.view
    }
  }

  move(id: number, p: Pt, now: number) {
    const prev = this.points.get(id)
    if (!prev) return
    this.points.set(id, p)
    if (this.two) {
      if (this.points.size >= 2) this.twoFingers()
      return
    }
    if (!this.down) return
    if (!this.moved && Math.hypot(p.x - this.down.x, p.y - this.down.y) > MOVE_PX) {
      this.moved = true
      clearTimeout(this.long)
      if (this.host.controlling() && !this.outside && !this.consumed) {
        this.dragging = true
        this.host.send({ t: 'down', ...this.norm(this.down) })
      }
    }
    if (!this.moved) return
    if (this.dragging) {
      if (now - this.lastMove >= 16) {
        this.lastMove = now
        this.host.send({ t: 'move', ...this.norm(p) }, false)
      }
    } else if (this.view.scale > 1 && !this.host.controlling()) {
      this.setView({ ...this.view, x: this.view.x + p.x - prev.x, y: this.view.y + p.y - prev.y })
    }
  }

  private twoFingers() {
    const c = this.centre()
    const ratio = this.spread() / this.d0
    const travelled = Math.hypot(c.x - this.c0.x, c.y - this.c0.y) > TWO_FINGER_PX
    if (this.mode === 'undecided') {
      if (this.host.zoomLocked()) {
        if (travelled && this.host.controlling()) this.mode = 'scroll'
      } else if (Math.abs(ratio - 1) > 0.08) this.mode = 'zoom'
      else if (travelled) this.mode = this.host.controlling() && this.v0.scale <= 1.01 ? 'scroll' : 'pan'
    }
    if (this.mode === 'scroll') {
      const dx = c.x - this.last.x
      const dy = c.y - this.last.y
      if (Math.hypot(dx, dy) < 2) return
      const k = this.host.screenW() / Math.max(this.host.box().width, 1) // phone px → computer px
      this.host.send({ t: 'scroll', dx: Math.round(dx * k) + 0, dy: Math.round(dy * k) + 0 })
    } else if (this.mode !== 'undecided') {
      const b = this.host.box()
      const scale = this.mode === 'zoom' ? clamp(this.v0.scale * ratio, 1, MAX_ZOOM) : this.v0.scale
      // the spot under the fingers at the start stays under them
      const px = (this.c0.x - b.left - this.v0.x) / this.v0.scale
      const py = (this.c0.y - b.top - this.v0.y) / this.v0.scale
      this.setView({ scale, x: c.x - b.left - px * scale, y: c.y - b.top - py * scale })
    }
    this.last = c
  }

  /** A finger lifted; `cancelled` when the system took the touch over (a call, a system gesture): not a tap. */
  end(id: number, p: Pt, now: number, cancelled = false) {
    if (!this.points.delete(id)) return
    clearTimeout(this.long)
    if (this.two) {
      if (this.points.size === 0) this.two = false
      return
    }
    if (this.dragging) {
      this.host.send({ t: 'up', ...this.norm(p) })
      this.dragging = false
    } else if (!this.moved && !this.consumed && !this.outside && !cancelled) this.tap(p, now)
    this.down = null
  }

  private tap(p: Pt, now: number) {
    if (!this.host.controlling()) return
    const double = now - this.lastTap.at < DOUBLE_TAP_MS && Math.hypot(p.x - this.lastTap.x, p.y - this.lastTap.y) < DOUBLE_TAP_PX
    // a real double-click is two clicks, the second carrying click-count 2
    this.host.send({ t: 'click', ...this.norm(p), b: 'left', n: double ? 2 : 1 })
    this.lastTap = double ? { at: -Infinity, x: 0, y: 0 } : { at: now, ...p }
  }

  /** Leaving the view: never leave the mouse button held down there. */
  release() {
    clearTimeout(this.long)
    if (this.dragging) {
      const p = [...this.points.values()][0] ?? this.down
      if (p) this.host.send({ t: 'up', ...this.norm(p) })
    }
    this.dragging = this.two = false
    this.points.clear()
    this.down = null
  }

  private pair() {
    const [a, b] = this.points.values()
    return [a, b] as const
  }
  private centre(): Pt {
    const [a, b] = this.pair()
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }
  }
  private spread() {
    const [a, b] = this.pair()
    return Math.hypot(a.x - b.x, a.y - b.y)
  }
}

// ---- typing ----

/** What the hidden text box holds when "empty", so Backspace always has something to delete and is noticed. */
export const SENTINEL = '\u200b\u200b'

/** What was typed, from the box before and after: how many characters went, and what came. Works for plain keys,
 * swipe typing, dictation and autocorrect, which replace whole words. */
export function typedDiff(before: string, after: string): { back: number; text: string } {
  const a = Array.from(before)
  const b = Array.from(after)
  let same = 0
  while (same < a.length && same < b.length && a[same] === b[same]) same++
  return { back: a.length - same, text: b.slice(same).join('').replaceAll('\u200b', '') }
}

/** The events for typed text: Return is a key; with modifiers held (⌘ then C) each character is a key press. */
export function typedEvents(d: { back: number; text: string }, mods: Mod[]): Record<string, unknown>[] {
  const out: Record<string, unknown>[] = []
  let held = mods
  for (let i = 0; i < d.back; i++) {
    out.push({ t: 'key', k: 'backspace', mods: held })
    held = []
  }
  let run = ''
  const flush = () => {
    if (run) out.push({ t: 'text', s: run })
    run = ''
  }
  for (const ch of d.text) {
    if (ch === '\n') {
      flush()
      out.push({ t: 'key', k: 'enter', mods: held })
      held = []
    } else if (held.length) {
      out.push({ t: 'key', k: ch === ' ' ? 'space' : ch.toLowerCase(), mods: held })
      held = []
    } else run += ch
  }
  flush()
  return out
}
