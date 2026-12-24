import { type ReactNode, type RefObject, useCallback, useEffect, useRef, useState } from 'react'
import { ApprovalDialog } from './Chat'
import type { Approval, SessionState } from './chatState'
import { Dialog } from './Dialog'
import { Icon, type IconName } from './icons'
import { keyEvent, type Mod } from './input'
import type { ControlState } from './screen'
import { FIT, fitted, SENTINEL, TouchControl, typedDiff, typedEvents, type View } from './touch'

const KEYS: [string, string][] = [
  ['esc', 'escape'], ['tab', 'tab'], ['⌫', 'backspace'], ['⏎', 'enter'], ['←', 'left'], ['↑', 'up'], ['↓', 'down'],
  ['→', 'right'], ['del', 'delete'], ['home', 'home'], ['end', 'end'],
]
const MODS_MAC: [string, Mod][] = [['⌘', 'cmd'], ['⌥', 'alt'], ['⌃', 'ctrl'], ['⇧', 'shift']]
const MODS_WIN: [string, Mod][] = [['Ctrl', 'ctrl'], ['Alt', 'alt'], ['⊞', 'cmd'], ['Shift', 'shift']]

/** Tapping a button must not take the focus from the typing box (that would close the on-screen keyboard). */
const keepFocus = (e: { preventDefault(): void }) => e.preventDefault()

/**
 * The computer full-screen under your fingers, like the phone app's take-over view (mobile control_screen.dart):
 * a rail of round buttons (at the side, or along the bottom when the phone is upright), touch gestures on the
 * picture (touch.ts), and the on-screen keyboard with a row of the keys it lacks. The picture itself stays in
 * Session's stage; this adds the touch handling to it while it's shown.
 */
export function TouchView({
  stage,
  video,
  control,
  canControl,
  watchOnly,
  targetIsMac,
  send,
  onToggleControl,
  onClose,
  sound,
  onToggleSound,
  curtain,
  onClipboard,
  warning,
  stats,
  approval,
  state,
}: {
  stage: RefObject<HTMLDivElement | null>
  video: RefObject<HTMLVideoElement | null>
  control: ControlState
  canControl: boolean
  watchOnly: boolean
  targetIsMac: boolean
  send: (ev: Record<string, unknown>, reliable?: boolean) => void
  onToggleControl: () => void
  onClose: () => void
  sound: boolean
  onToggleSound: () => void
  curtain: { on: boolean; toggle: () => void } | null
  onClipboard: ((what: 'paste' | 'send' | 'get') => void) | null
  warning: string
  stats: string
  approval: Approval | null
  state: SessionState
}) {
  const [zoomLocked, setZoomLocked] = useState(true) // so scrolling with two fingers can't zoom by accident
  const [zoomed, setZoomed] = useState(false)
  const [showKeys, setShowKeys] = useState(false)
  const [mods, setMods] = useState<Mod[]>([])
  const [showStats, setShowStats] = useState(false)
  const [clip, setClip] = useState(false)
  const [details, setDetails] = useState('') // the approval shown in full (its call id)
  const touch = useRef<TouchControl | null>(null)
  const now = useRef({ control, zoomLocked, mods })
  now.current = { control, zoomLocked, mods }

  // ---- gestures on the picture ----
  useEffect(() => {
    const el = stage.current
    const v = video.current
    if (!el || !v) return
    const host = {
      send,
      box: () => fitted(el.clientWidth, el.clientHeight, v.videoWidth || now.current.control.w, v.videoHeight || now.current.control.h),
      screenW: () => now.current.control.w,
      controlling: () => now.current.control.on,
      zoomLocked: () => now.current.zoomLocked,
      onView: (view: View) => {
        // the video element fills the area and centres the picture in it: scale about the picture's corner
        const b = host.box()
        v.style.transformOrigin = `${b.left}px ${b.top}px`
        v.style.transform = view === FIT ? '' : `translate(${view.x}px, ${view.y}px) scale(${view.scale})`
        setZoomed(view.scale > 1.01)
      },
    }
    const t = new TouchControl(host)
    touch.current = t
    const at = (e: PointerEvent) => {
      const r = el.getBoundingClientRect()
      return { x: e.clientX - r.left, y: e.clientY - r.top }
    }
    const down = (e: PointerEvent) => {
      if (e.pointerType === 'mouse' || (e.target as HTMLElement).closest('button')) return
      try {
        el.setPointerCapture(e.pointerId)
      } catch {
        /* the finger is already up */
      }
      t.start(e.pointerId, at(e))
    }
    const move = (e: PointerEvent) => t.move(e.pointerId, at(e), e.timeStamp)
    const up = (e: PointerEvent) => t.end(e.pointerId, at(e), e.timeStamp)
    const cancel = (e: PointerEvent) => t.end(e.pointerId, at(e), e.timeStamp, true)
    // no made-up mouse events, page zoom, scrolling or text selection from touches on the picture; the typing box
    // also keeps the focus this way
    const block = (e: TouchEvent) => {
      if (!(e.target as HTMLElement).closest('button')) e.preventDefault()
    }
    el.addEventListener('pointerdown', down)
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', up)
    el.addEventListener('pointercancel', cancel)
    el.addEventListener('touchstart', block, { passive: false })
    el.addEventListener('touchmove', block, { passive: false })
    const size = new ResizeObserver(() => t.resized())
    size.observe(el)
    return () => {
      t.release()
      size.disconnect()
      el.removeEventListener('pointerdown', down)
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', up)
      el.removeEventListener('pointercancel', cancel)
      el.removeEventListener('touchstart', block)
      el.removeEventListener('touchmove', block)
      v.style.transform = v.style.transformOrigin = ''
      touch.current = null
    }
  }, [stage, video, send])

  // ---- typing: a hidden box holds the on-screen keyboard; what changes in it is sent ----
  const box = useRef<HTMLTextAreaElement>(null)
  const held = useRef(SENTINEL)
  const reset = useCallback(() => {
    held.current = SENTINEL
    if (box.current) {
      box.current.value = SENTINEL
      box.current.setSelectionRange(SENTINEL.length, SENTINEL.length)
    }
  }, [])
  const clearMods = () => now.current.mods.length && setMods([])

  function typed(composing: boolean) {
    const value = box.current?.value ?? SENTINEL
    const d = typedDiff(held.current, value)
    held.current = value
    if (now.current.control.on) for (const e of typedEvents(d, now.current.mods)) send(e)
    if (d.back || d.text) clearMods()
    // start afresh whenever nothing is half-written, so the keyboard has no old text to correct
    if (!composing && (value.length < SENTINEL.length || value.includes('\n') || value.length > 200)) reset()
  }
  const key = (k: string) => {
    send({ t: 'key', k, mods: now.current.mods })
    clearMods()
    reset()
  }
  const toggleKeyboard = () => {
    if (showKeys) box.current?.blur()
    else {
      reset()
      box.current?.focus({ preventScroll: true }) // must be inside the tap, or iOS shows no keyboard
    }
  }
  useEffect(() => {
    if (!control.on) box.current?.blur()
  }, [control.on])

  const button = (icon: IconName, label: string, onClick: () => void, o: { on?: boolean; tone?: string; disabled?: boolean } = {}) => (
    <button
      type="button"
      className={`round ${o.on ? 'on' : ''} ${o.tone ?? ''}`}
      aria-label={label}
      aria-pressed={o.on}
      title={label}
      disabled={o.disabled}
      onMouseDown={keepFocus}
      onClick={onClick}
    >
      <Icon name={icon} size={20} />
    </button>
  )

  return (
    <>
      <div className="rail" role="toolbar" aria-label="Screen controls">
        {button('close', 'Close', onClose)}
        {!watchOnly &&
          button(control.on ? 'touch' : 'eye', control.on ? 'Controlling. Tap to stop' : 'Take control', onToggleControl, {
            tone: control.on ? 'live' : '',
            disabled: !canControl && !control.on,
          })}
        {control.on && button('keyboard', showKeys ? 'Hide the keyboard' : 'Keyboard', toggleKeyboard, { on: showKeys })}
        {button(
          zoomLocked ? 'lock' : 'unlock',
          zoomLocked ? 'Zoom locked. Tap to allow pinch zoom' : 'Zoom unlocked. Tap to lock',
          () => setZoomLocked(!zoomLocked),
          { on: !zoomLocked },
        )}
        {zoomed && button('zoomFit', 'Fit to screen', () => touch.current?.fit())}
        {button(sound ? 'sound' : 'soundOff', sound ? 'Mute the computer’s sound' : 'Play the computer’s sound', onToggleSound, { on: sound })}
        {onClipboard && button('clipboard', 'Clipboard', () => setClip(true))}
        {curtain &&
          button('curtain', curtain.on ? 'Curtain on. Tap to show the computer’s screen again' : 'Privacy curtain: black out the computer’s own screen', curtain.toggle, {
            on: curtain.on,
          })}
        {button('speed', showStats ? 'Hide stream speed' : 'Show stream speed', () => setShowStats(!showStats), { on: showStats })}
        {warning && button('warning', 'Needs attention', () => state.notice(warning), { tone: 'warn' })}
      </div>

      <textarea
        ref={box}
        className="type-box"
        aria-label="Type on the computer"
        defaultValue={SENTINEL}
        autoCapitalize="none"
        autoCorrect="off"
        autoComplete="off"
        spellCheck={false}
        tabIndex={-1}
        onFocus={() => setShowKeys(true)}
        onBlur={() => {
          setShowKeys(false)
          setMods([])
        }}
        onInput={(e) => typed((e.nativeEvent as InputEvent).isComposing)}
        onCompositionEnd={() => typed(false)}
        onKeyDown={(e) => {
          e.stopPropagation()
          // a real keyboard (Bluetooth): arrows, Escape and shortcuts don't change the box, so send them from here
          const plain = e.key.length === 1 || ['Enter', 'Backspace', 'Unidentified'].includes(e.key)
          if (e.nativeEvent.isComposing || (plain && !e.metaKey && !e.ctrlKey)) return
          const out = keyEvent(e.nativeEvent, true, targetIsMac)
          if (!out) return
          e.preventDefault()
          send(out)
        }}
      />

      {showKeys && (
        <div className="keys" role="toolbar" aria-label="More keys" onMouseDown={keepFocus}>
          {(targetIsMac ? MODS_MAC : MODS_WIN).map(([label, m]) => (
            <button
              key={m}
              type="button"
              className={mods.includes(m) ? 'on' : ''}
              aria-pressed={mods.includes(m)}
              onClick={() => setMods(mods.includes(m) ? mods.filter((x) => x !== m) : [...mods, m])}
            >
              {label}
            </button>
          ))}
          {KEYS.map(([label, k]) => (
            <button key={k} type="button" aria-label={k} onClick={() => key(k)}>
              {label}
            </button>
          ))}
        </div>
      )}

      {showStats && stats && <div className="stats">{stats}</div>}

      {approval &&
        (details === approval.callId ? (
          <ApprovalDialog a={approval} state={state} />
        ) : (
          <div className="ask-tile" role="dialog" aria-label="Approve this action">
            <p>{approval.reason || `Allow ${approval.name}?`}</p>
            <div className="ask-actions">
              <button className="link" onClick={() => setDetails(approval.callId)}>
                Details
              </button>
              <button onClick={() => state.respond(false)}>Deny</button>
              <button className="primary" onClick={() => state.respond(true)}>
                Approve
              </button>
            </div>
          </div>
        ))}

      {clip && onClipboard && (
        <Dialog title="Clipboard" onClose={() => setClip(false)}>
          <SheetItem icon="clipboard" title="Paste my phone’s clipboard here" sub="Puts it on the computer’s clipboard and pastes it where the cursor is" onClick={() => (setClip(false), onClipboard('paste'))} />
          <SheetItem icon="send" title="Send my clipboard to the computer" sub="Just copy it there; paste it yourself" onClick={() => (setClip(false), onClipboard('send'))} />
          <SheetItem icon="copy" title="Copy the computer’s clipboard to my phone" sub="Then paste it anywhere on your phone" onClick={() => (setClip(false), onClipboard('get'))} />
        </Dialog>
      )}
    </>
  )
}

function SheetItem({ icon, title, sub, onClick }: { icon: IconName; title: ReactNode; sub: ReactNode; onClick: () => void }) {
  return (
    <button type="button" className="sheet-item" onClick={onClick}>
      <Icon name={icon} size={20} />
      <span>
        {title}
        <span className="sub">{sub}</span>
      </span>
    </button>
  )
}
