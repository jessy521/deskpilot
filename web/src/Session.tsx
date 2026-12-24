import type { RemoteAudioTrack, RemoteVideoTrack } from 'livekit-client'
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { devices, liveKitToken, socketUrl } from './api'
import { go } from './App'
import { ApprovalDialog, ChatPanel, PermissionsDialog, statusText, Toast } from './Chat'
import { BrowseClient } from './browse'
import { FileTransfers } from './files'
import { FilesPanel } from './FilesPanel'
import { type GuestSession, guestLiveKitToken, guestSocketUrl, inviteAlive } from './guest'
import { PairKeys } from './e2ee'
import { clipboardShortcut, isDrag, isMacPlatform, keyEvent, LOCKED_KEYS, ScrollSum, systemShortcuts, toFrame, wheelPixels } from './input'
import { Icon, IconButton } from './icons'
import { context as notifyContext, firstLine, markTitle, shouldNotify, show as showNotification } from './notify'
import { prefs } from './prefs'
import { connection, describe as describeQuality, QUALITY_TEXT, type Sample } from './quality'
import { type ControlState, ScreenLink } from './screen'
import { allows, SessionState } from './chatState'
import { ControlSocket, type Message } from './socket'
import { computers, thumbChanged } from './computers'
import { isTouch, usePhone } from './device'
import { Confirm, Dialog } from './Dialog'
import { ModelsDialog } from './ModelsDialog'
import { PairDialog } from './PairDialog'
import { TouchView } from './TouchView'
import { computerKeys, forgetComputer, identity, saveThumb } from './store'

const SOUND = 'lapwing.sound'
const CHAT = 'lapwing.chatOpen'
const FILES = 'lapwing.filesOpen'
const ZOOM = 'lapwing.zoomActual'
const EXACT = 'lapwing.exactKeys'
const SHOW_SCREEN = 'lapwing.showScreen'
const HIDDEN_STOP_MS = 60_000

const pref = (k: string, d: boolean) => {
  try {
    const v = localStorage.getItem(k)
    return v === null ? d : v === '1'
  } catch {
    return d
  }
}
const setPref = (k: string, v: boolean) => {
  try {
    localStorage.setItem(k, v ? '1' : '0')
  } catch {
    /* fine */
  }
}

const viewerIsMac = isMacPlatform(
  (navigator as { userAgentData?: { platform?: string } }).userAgentData?.platform || navigator.platform || navigator.userAgent,
)

type Phase = 'loading' | 'unpaired' | 'offline' | 'waiting' | 'connecting' | 'live' | 'error' | 'ended'

/**
 * One computer's screen (and, for this browser's own computers, its chat and menus). With `guest` it's someone
 * invited for one session (guest.ts): no account, no chat, files or menus; it introduces itself on the same
 * connection, waits to be let in, then watches (and controls the apps it was allowed).
 */
export default function Session({ deviceId, guest }: { deviceId: string; guest?: GuestSession & { onLeave: () => void } }) {
  const [name, setName] = useState('')
  const [targetIsMac, setTargetIsMac] = useState(true)
  const [phase, setPhase] = useState<Phase>('loading')
  const [note, setNote] = useState('')
  const [reconnecting, setReconnecting] = useState(false)
  const [control, setControl] = useState<ControlState>({ on: false, allowed: true, trusted: true, locked: false, w: 16, h: 10 })
  const [sound, setSound] = useState(() => pref(SOUND, true))
  const [soundBlocked, setSoundBlocked] = useState(false)
  const [exact, setExact] = useState(() => pref(EXACT, false))
  const [menu, setMenu] = useState(false)
  const [sample, setSample] = useState<Sample | null>(null)
  const [guestUntil, setGuestUntil] = useState(0) // guests: when the invite ends (unix seconds)
  const [, setTick] = useState(0) // redraws the guest's countdown
  useEffect(() => {
    if (!guest || !guestUntil) return
    const t = setInterval(() => {
      setTick((n) => n + 1)
      if (Date.now() / 1000 >= guestUntil) {
        setPhase('ended')
        setNote('The invite\u2019s time is up.')
      }
    }, 15_000)
    return () => clearInterval(t)
  }, [guest, guestUntil])
  // asleep: the computer said it was going to sleep; wakeAt: when this browser asked it to wake (see the phone's
  // sleep_state.dart: a wake request is collected during the computer's short dark wakes)
  const [sleep, setSleep] = useState<{ asleep: boolean; wakeAt: number | null; error: string }>({ asleep: false, wakeAt: null, error: '' })
  const [actualSize, setActualSize] = useState(() => pref(ZOOM, false))
  const menuBox = useRef<HTMLDivElement>(null)
  const [isFull, setIsFull] = useState(false)
  const [chatOpen, setChatOpen] = useState(() => pref(CHAT, true) && !pref(FILES, false))
  const [filesOpen, setFilesOpen] = useState(() => pref(FILES, false) && !isTouch()) // shares the chat's place: one at a time
  const [showRules, setShowRules] = useState(false)
  // phones: the screen on top and the chat under it, and the touch view over everything (TouchView.tsx)
  const phone = usePhone()
  const [touch] = useState(isTouch)
  const [touchView, setTouchView] = useState(false)
  const [showScreen, setShowScreen] = useState(() => pref(SHOW_SCREEN, true))
  const [showModels, setShowModels] = useState(false)
  const [confirmLock, setConfirmLock] = useState(false)
  const [pairing, setPairing] = useState(false)
  const [copyText, setCopyText] = useState('') // the computer's clipboard, waiting for a tap to be copied here
  // control wanted in the touch view: taken as soon as the screen is up, and again after a reconnect
  const wantControl = useRef(false)
  const askedOn = useRef<ScreenLink | null>(null)

  const videoEl = useRef<HTMLVideoElement>(null)
  const audioEl = useRef<HTMLAudioElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const root = useRef<HTMLDivElement>(null)
  const socket = useRef<ControlSocket | null>(null)
  const screen = useRef<ScreenLink | null>(null)
  const keys = useRef<PairKeys | null>(null)
  const mediaKey = useRef<string | null>(null)
  const videoTrack = useRef<RemoteVideoTrack | null>(null)
  const audioTrack = useRef<RemoteAudioTrack | null>(null)
  const controlRef = useRef(control)
  controlRef.current = control

  // chat, approvals, files, clipboard and rules (everything but the screen) — see session.ts, files.ts
  const [state] = useState(() => new SessionState((t, p) => void socket.current?.send(t, p)))
  const [files] = useState(
    () =>
      new FileTransfers(
        (t, p) => socket.current?.send(t, p),
        (f) => state.addFile(f),
        () => state.fileChanged(),
        () => socket.current?.buffered ?? 0,
      ),
  )
  const [browse] = useState(() => new BrowseClient((t, p) => void socket.current?.send(t, p)))
  const snap = useSyncExternalStore(state.subscribe, state.snapshot)
  useEffect(() => {
    state.onFile = (t, p) => files.handle(t, p)
    state.onClipboard = (text) => {
      const auto = Date.now() < state.quietClipboardUntil // after Ctrl+C / ⌘C during take-over
      navigator.clipboard.writeText(text).then(
        () => state.notice(auto ? `Copied: “${preview(text)}”` : `The computer's clipboard is on this computer's clipboard: “${preview(text)}”`),
        () => {
          // iOS only copies during a tap: show the text with a Copy button
          if (isTouch()) setCopyText(text)
          else state.notice('This browser blocked its clipboard. Click the clipboard icon in the address bar and choose Allow, or click the page and try again.')
        },
      )
    }
  }, [state, files])

  // ---- the screen (LiveKit) ----
  // the last picture of this computer, kept in this browser for the computer list (never sent anywhere)
  const keepPicture = useCallback(() => {
    if (guest) return // a guest keeps nothing of the computer
    const v = videoEl.current
    if (!v || !v.videoWidth || !videoTrack.current) return
    const w = 320
    const h = Math.round((v.videoHeight / v.videoWidth) * w)
    const c = document.createElement('canvas')
    c.width = w
    c.height = h
    c.getContext('2d')?.drawImage(v, 0, 0, w, h)
    c.toBlob(
      (blob) => {
        if (!blob) return
        void saveThumb(deviceId, blob).then(() => thumbChanged(deviceId, blob))
      },
      'image/jpeg',
      0.7,
    )
  }, [deviceId, guest])

  const stopScreen = useCallback(async () => {
    keepPicture()
    const s = screen.current
    screen.current = null
    videoTrack.current?.detach()
    audioTrack.current?.detach()
    videoTrack.current = audioTrack.current = null
    await s?.dispose()
  }, [keepPicture])

  // refresh it now and then too, so the list stays current even if the tab is just closed
  useEffect(() => {
    const t = setInterval(keepPicture, 60_000)
    return () => clearInterval(t)
  }, [keepPicture])

  const startScreen = useCallback(
    async (key: string) => {
      if (!keys.current) return
      await stopScreen()
      const link = new ScreenLink(keys.current, {
        onVideo: (t) => {
          videoTrack.current?.detach()
          videoTrack.current = t
          if (t && videoEl.current) t.attach(videoEl.current)
          if (t) {
            setPhase('live')
            setTimeout(keepPicture, 3000) // the first picture for the computer list
          }
        },
        onAudio: (t) => {
          audioTrack.current?.detach()
          audioTrack.current = t
          if (t && audioEl.current) {
            t.attach(audioEl.current)
            audioEl.current.muted = !pref(SOUND, true)
            audioEl.current.play().then(() => setSoundBlocked(false), () => setSoundBlocked(true))
          }
        },
        onState: (s) => {
          setControl(s)
          if (wantControl.current && !s.on && s.allowed && askedOn.current !== link) {
            askedOn.current = link
            link.setControl(true)
          }
        },
        onReconnecting: setReconnecting,
        onLost: () => {
          if (screen.current !== link) return
          setPhase('connecting')
          void socket.current?.send('stream.start', {}) // ask again; a fresh key and room come back
        },
      })
      screen.current = link
      try {
        const t = guest ? await guestLiveKitToken(guest) : await liveKitToken(deviceId)
        if (screen.current !== link) return
        await link.connect(t.url, t.token, key)
      } catch (e) {
        if (screen.current === link) {
          setPhase('error')
          setNote(`Couldn't show the screen: ${(e as Error).message}`)
        }
      }
    },
    [deviceId, guest, stopScreen, keepPicture],
  )

  // ---- the control channel ----
  useEffect(() => {
    let cancelled = false
    let hiddenSince = 0
    let hiddenTimer: ReturnType<typeof setTimeout> | undefined

    async function openGuest(g: GuestSession) {
      let admitted = false
      setName(g.link.computerName)
      setTargetIsMac(g.link.computerIsMac)
      setPhase('waiting')
      keys.current = g.keys
      const s = new ControlSocket(() => guestSocketUrl(g), g.keys, {
        onConnection: (up) => {
          if (!up) {
            // stopped at the computer or expired: the server closed the connection and forgets the invite
            if (admitted)
              void inviteAlive(g).then((alive) => {
                if (alive || cancelled) return
                setPhase('ended')
                setNote('The session has ended.')
                s.close()
                void stopScreen()
              })
            return
          }
          // first (and after a dropped connection, if not let in yet): introduce ourselves; the computer asks
          if (admitted) void s.send('stream.start', {})
          else s.sendPlain('guest.join', g.join)
        },
        onRejected: (reason) => {
          setPhase('ended')
          setNote(reason || 'The computer didn\u2019t let you in.')
          s.close()
          void stopScreen()
        },
        onMessage: (m: Message) => {
          switch (m.type) {
            case 'guest.admitted':
              admitted = true
              setGuestUntil(Number(m.payload.expires) || 0)
              setPhase('connecting')
              void s.send('stream.start', {})
              break
            case 'stream.key': {
              const k = String(m.payload.key ?? '')
              if (k && k !== mediaKey.current) {
                mediaKey.current = k
                void startScreen(k)
              }
              break
            }
            case 'device.status':
              if (m.payload.online === false) {
                setPhase('offline')
                void stopScreen()
                mediaKey.current = null
              } else if (m.payload.online === true && admitted && !screen.current) {
                setPhase('connecting')
                void s.send('stream.start', {})
              }
              break
          }
        },
      })
      socket.current = s
      s.connect()
    }

    async function open() {
      if (guest) return openGuest(guest)
      const [stored, me, list] = await Promise.all([computerKeys(deviceId), identity(), devices().catch(() => [])])
      if (cancelled) return
      const dev = list.find((d) => d.id === deviceId)
      setName(dev?.name || stored?.name || 'Computer')
      setTargetIsMac((dev?.os ?? 'darwin') === 'darwin')
      if (!stored) {
        setPhase('unpaired')
        return
      }
      if (dev && !dev.online) {
        setPhase('offline')
        setSleep({ asleep: !!dev.asleep, wakeAt: dev.wake_at ?? null, error: '' })
      }
      else setPhase('connecting')
      keys.current = new PairKeys(stored.keys, deviceId, me.id)
      const s = new ControlSocket(() => socketUrl(deviceId), keys.current, {
        onConnection: (up) => {
          if (!up) return
          state.catchUp() // replies, tool steps and approvals sent while this browser was away
          void s.send('stream.start', {})
        },
        onRejected: () => {
          void forgetComputer(deviceId)
          setPhase('unpaired')
          setNote('This computer no longer knows this browser (it was removed there). Pair it again from Lapwing on the computer.')
        },
        onMessage: (m: Message) => {
          if (m.type.startsWith('fs.')) {
            browse.handle(m.type, m.payload) // the file browser's replies
            return
          }
          if (m.type !== 'stream.key' && m.type !== 'device.status') state.apply(m.type, m.payload)
          switch (m.type) {
            case 'stream.key': {
              const k = String(m.payload.key ?? '')
              if (k && k !== mediaKey.current) {
                mediaKey.current = k
                setPhase((p) => (p === 'live' ? p : 'connecting'))
                void startScreen(k)
              }
              break
            }
            case 'device.status':
              setSleep((z) => ({
                asleep: m.payload.asleep === true,
                wakeAt: typeof m.payload.wake_at === 'number' ? m.payload.wake_at : m.payload.online ? null : z.wakeAt,
                error: m.payload.online || m.payload.asleep ? '' : z.error,
              }))
              if (m.payload.online === false) {
                setPhase('offline')
                void stopScreen()
                mediaKey.current = null
              } else if (m.payload.online === true) {
                setPhase((p) => (p === 'offline' ? 'connecting' : p))
                if (!screen.current) void s.send('stream.start', {})
              }
              break
            case 'error':
              if (m.payload.code === 'paused') {
                setNote(String(m.payload.message ?? 'This browser is paused.'))
                setPhase('error')
              } else if (m.payload.code === 'device_offline') {
                setSleep((z) =>
                  z.wakeAt
                    ? { asleep: false, wakeAt: null, error: 'It\u2019s off or has no internet, so it can\u2019t be woken. Lapwing can only wake a computer that went to sleep.' }
                    : z,
                )
              } else if (m.payload.code === 'screen') {
                setNote(String(m.payload.message ?? 'The screen couldn\u2019t start.'))
              }
              break
          }
        },
      })
      socket.current = s
      s.connect()
    }
    void open().catch((e: Error) => {
      setPhase('error')
      setNote(e.message)
    })

    // hidden for a minute: stop the stream (saves the computer's CPU and your data); back: start again
    const onVisibility = () => {
      if (document.hidden) {
        hiddenSince = Date.now()
        hiddenTimer = setTimeout(() => {
          void socket.current?.send('stream.stop', {})
          mediaKey.current = null
          void stopScreen()
        }, HIDDEN_STOP_MS)
      } else {
        clearTimeout(hiddenTimer)
        socket.current?.check()
        if (hiddenSince && !screen.current) void socket.current?.send('stream.start', {})
        hiddenSince = 0
      }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      cancelled = true
      clearTimeout(hiddenTimer)
      document.removeEventListener('visibilitychange', onVisibility)
      const s = socket.current
      socket.current = null
      void s?.send('stream.stop', {}).finally(() => s.close())
      void stopScreen()
    }
  }, [deviceId, guest, startScreen, stopScreen, state])

  // background notifications (while the tab is open): the agent wants an OK, or finished a task
  const wasBusy = useRef(false)
  useEffect(() => {
    markTitle(!!snap.approval)
    const c = notifyContext(prefs.get().notifications)
    if (snap.approval && shouldNotify(c)) {
      showNotification(`Lapwing: ${name || 'your computer'} needs your OK`, snap.approval.reason || `The agent wants to run ${snap.approval.name}.`, 'approval')
    }
  }, [snap.approval, name])
  useEffect(() => {
    const busy = snap.agentState !== 'idle'
    if (wasBusy.current && !busy) {
      const c = notifyContext(prefs.get().notifications)
      const last = [...snap.timeline].reverse().find((i) => i.kind === 'message' && i.sender === 'agent')
      if (shouldNotify(c)) {
        showNotification(`Lapwing: done on ${name || 'your computer'}`, last && last.kind === 'message' ? firstLine(last.text) : 'The agent finished.', 'done')
      }
    }
    wasBusy.current = busy
  }, [snap.agentState, snap.timeline, name])
  useEffect(() => () => markTitle(false), [])

  // the connection dot: a sample every 2 s while the screen is up
  useEffect(() => {
    const t = setInterval(async () => setSample((await screen.current?.sample()) ?? null), 2000)
    return () => clearInterval(t)
  }, [])

  // the ⋯ menu closes on a click outside it or Escape
  useEffect(() => {
    if (!menu) return
    const onDown = (e: MouseEvent) => {
      if (!menuBox.current?.contains(e.target as Node)) setMenu(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setMenu(false)
    addEventListener('pointerdown', onDown) // (iOS sends no mouse events for taps on plain areas)
    addEventListener('keydown', onKey)
    return () => {
      removeEventListener('pointerdown', onDown)
      removeEventListener('keydown', onKey)
    }
  }, [menu])

  // ---- take-over input ----
  const send = useCallback((ev: Record<string, unknown>, reliable = true) => screen.current?.send(ev, reliable), [])

  const toggleControl = useCallback(() => {
    const on = !controlRef.current.on
    wantControl.current = on && isTouch()
    askedOn.current = screen.current
    screen.current?.setControl(on)
    if (on && !isTouch()) stage.current?.focus()
  }, [])

  // The touch view has its own history entry, so swiping back closes it and not the whole session
  const openTouchView = useCallback((takeControl = false) => {
    if (!history.state?.touchView) history.pushState({ touchView: true }, '', location.pathname)
    setTouchView(true)
    if (takeControl && !controlRef.current.on) {
      wantControl.current = true
      if (screen.current) {
        askedOn.current = screen.current
        screen.current.setControl(true)
      }
    }
  }, [])
  useEffect(() => {
    if (!touchView) return
    const closed = () => setTouchView(false)
    addEventListener('popstate', closed)
    return () => {
      removeEventListener('popstate', closed)
      wantControl.current = false
      if (controlRef.current.on) screen.current?.setControl(false)
    }
  }, [touchView])

  useEffect(() => {
    const el = stage.current
    const video = videoEl.current
    if (!el || !video || !control.on || touchView) return // touches: TouchView.tsx
    let raf = 0
    let pendingMove: { x: number; y: number } | null = null
    let text = ''
    const scroll = new ScrollSum()
    let press: { x: number; y: number; px: number; py: number; dragging: boolean } | null = null
    const point = (e: { clientX: number; clientY: number }) =>
      toFrame(e.clientX, e.clientY, video.getBoundingClientRect(), controlRef.current.w, controlRef.current.h)

    const frame = () => {
      raf = 0
      if (pendingMove) send({ t: 'move', ...pendingMove }, false)
      pendingMove = null
      const s = scroll.take()
      if (s) send({ t: 'scroll', ...s })
      if (text) send({ t: 'text', s: text })
      text = ''
    }
    const soon = () => {
      if (!raf) raf = requestAnimationFrame(frame)
    }
    const flushNow = () => {
      if (raf) cancelAnimationFrame(raf)
      frame()
    }

    const onMove = (e: PointerEvent) => {
      const p = point(e)
      if (!p) return
      if (press && !press.dragging && isDrag(e.clientX - press.px, e.clientY - press.py)) {
        press.dragging = true
        flushNow()
        send({ t: 'down', x: press.x, y: press.y })
      }
      pendingMove = p
      soon()
    }
    const onDown = (e: PointerEvent) => {
      if (e.button !== 0) return
      const p = point(e)
      if (!p) return
      el.focus()
      el.setPointerCapture(e.pointerId)
      press = { ...p, px: e.clientX, py: e.clientY, dragging: false }
    }
    const onUp = (e: PointerEvent) => {
      if (e.button !== 0 || !press) return
      const p = point(e) ?? { x: press.x, y: press.y }
      flushNow()
      if (press.dragging) send({ t: 'up', ...p })
      else send({ t: 'click', x: press.x, y: press.y, b: 'left', n: e.detail >= 2 ? 2 : 1 })
      press = null
    }
    const onContext = (e: MouseEvent) => {
      e.preventDefault()
      const p = point(e)
      if (p) {
        flushNow()
        send({ t: 'click', ...p, b: 'right', n: 1 })
      }
    }
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      scroll.add(wheelPixels(e))
      soon()
    }
    // Clipboard across, like any remote desktop: your paste shortcut sends your clipboard (from the browser's own
    // paste event, so no permission prompt) and the computer pastes it; copy or cut there brings its clipboard here.
    let pasteKey: Record<string, unknown> | null = null
    let pasteFallback: ReturnType<typeof setTimeout> | undefined
    const onPaste = (e: ClipboardEvent) => {
      if (!pasteKey) return
      e.preventDefault()
      clearTimeout(pasteFallback)
      const t = e.clipboardData?.getData('text/plain') ?? ''
      if (t) void socket.current?.send('clipboard.set', { text: t, paste: true })
      else send(pasteKey) // nothing as text (an image, files): just press paste there
      pasteKey = null
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.altKey && e.shiftKey && e.code === 'KeyC') return // the toggle, handled below
      const out = keyEvent(e, viewerIsMac, targetIsMac, exact)
      if (!out) return
      const clip = clipboardShortcut(e, viewerIsMac)
      if (clip === 'paste' && out.t === 'key') {
        flushNow()
        pasteKey = out // not prevented: the browser now fires 'paste' with this computer's clipboard
        clearTimeout(pasteFallback)
        pasteFallback = setTimeout(() => {
          if (pasteKey) send(pasteKey) // no paste event came: still press paste there
          pasteKey = null
        }, 250)
        return
      }
      e.preventDefault()
      if (clip === 'copy' || clip === 'cut') {
        setTimeout(() => {
          state.quietClipboardUntil = Date.now() + 3000
          void socket.current?.send('clipboard.get', {})
        }, 400) // after the computer has copied
      }
      if (out.t === 'text') {
        text += out.s
        soon()
      } else {
        flushNow()
        send(out)
      }
    }
    el.addEventListener('pointermove', onMove)
    el.addEventListener('pointerdown', onDown)
    el.addEventListener('pointerup', onUp)
    el.addEventListener('contextmenu', onContext)
    el.addEventListener('wheel', onWheel, { passive: false })
    el.addEventListener('keydown', onKey)
    document.addEventListener('paste', onPaste)
    return () => {
      if (raf) cancelAnimationFrame(raf)
      clearTimeout(pasteFallback)
      document.removeEventListener('paste', onPaste)
      el.removeEventListener('pointermove', onMove)
      el.removeEventListener('pointerdown', onDown)
      el.removeEventListener('pointerup', onUp)
      el.removeEventListener('contextmenu', onContext)
      el.removeEventListener('wheel', onWheel)
      el.removeEventListener('keydown', onKey)
    }
  }, [control.on, targetIsMac, exact, send, state, touchView])

  // page shortcuts: Ctrl+Alt+Shift+ C control, F full screen, M sound, Z zoom, K chat; ? lists them
  const shortcuts = useRef<Record<string, () => void>>({})
  const [help, setHelp] = useState(false)
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.altKey && e.shiftKey) {
        const act = { KeyC: toggleControl, ...shortcuts.current }[e.code]
        if (act) {
          e.preventDefault()
          act()
        }
        return
      }
      const typing = (e.target as HTMLElement | null)?.closest?.('input, textarea, [contenteditable]')
      if (e.key === '?' && !typing && !controlRef.current.on) {
        e.preventDefault()
        setHelp(true)
      }
    }
    addEventListener('keydown', on)
    return () => removeEventListener('keydown', on)
  }, [toggleControl])

  // while connecting: the last picture of this computer, blurred, so the page isn't just black
  const lastPicture = useSyncExternalStore(computers.subscribe, () => computers.get().rows?.find((r) => r.id === deviceId)?.thumb)

  // the whole session goes full screen, toolbar included, so "Exit full screen" is always there
  useEffect(() => {
    const on = () => setIsFull(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', on)
    return () => document.removeEventListener('fullscreenchange', on)
  }, [])

  async function fullScreen() {
    if (touch) return openTouchView() // iPhones have no full screen for pages
    const kb = (navigator as { keyboard?: { lock?: (keys?: string[]) => Promise<void>; unlock?: () => void } }).keyboard
    if (document.fullscreenElement) {
      kb?.unlock?.()
      await document.exitFullscreen().catch(() => {})
      return
    }
    if (!root.current) return
    await root.current.requestFullscreen().catch(() => {})
    // Chrome and Edge: ⌘Tab, Alt+Tab, ⌘W… reach the computer instead of this browser (not Escape)
    await kb?.lock?.(LOCKED_KEYS).catch(() => {})
    stage.current?.focus()
  }

  function toggleSound() {
    const on = !sound
    setSound(on)
    setPref(SOUND, on)
    if (audioEl.current) {
      audioEl.current.muted = !on
      if (on) audioEl.current.play().then(() => setSoundBlocked(false), () => setSoundBlocked(true))
    }
  }

  const status =
    phase === 'unpaired'
      ? note || 'This browser isn’t paired with this computer. On the computer, open Lapwing → Devices → Pair a browser…'
      : phase === 'offline'
        ? ''
        : phase === 'error'
          ? note
          : phase === 'waiting'
            ? `Waiting for ${name} to let you in…\nSomeone at that computer is being asked now.`
            : phase === 'ended'
              ? `${note}\nYou can close this page.`
          : phase === 'loading' || phase === 'connecting'
            ? 'Connecting to the screen…'
            : ''

  async function sendClipboard(paste: boolean) {
    setMenu(false)
    let text = ''
    try {
      text = await navigator.clipboard.readText()
    } catch {
      state.notice(touch ? 'Your phone didn’t give its clipboard. Try again and tap Paste when it asks.' : 'This browser blocked its clipboard. Click the clipboard icon in the address bar and choose Allow, then try again. (While controlling, Ctrl+V / ⌘V works without it.)')
      return
    }
    if (!text) {
      state.notice(touch ? 'Your clipboard has no text to send.' : 'This computer\u2019s clipboard has no text to send.')
      return
    }
    await socket.current?.send('clipboard.set', { text, paste })
  }

  const toggleChat = () => {
    setChatOpen(!chatOpen)
    setPref(CHAT, !chatOpen)
    if (!chatOpen && filesOpen) {
      setFilesOpen(false)
      setPref(FILES, false)
    }
  }
  const toggleFiles = () => {
    setFilesOpen(!filesOpen)
    setPref(FILES, !filesOpen)
    if (!filesOpen && chatOpen) setChatOpen(false) // (the chat's own pref stays: it comes back when Files closes)
    if (filesOpen) setChatOpen(pref(CHAT, true))
  }
  // a guest whose invite names no apps only watches: no take-over button, no banner about it
  const watchOnly = !!guest && !guest.link.control
  const canControl = control.allowed && allows(snap.policy, 'take_over') && !snap.policy.paused && !control.locked &&
    (!guest || guest.link.control) // a watch-only guest has nothing to control
  const WAKE_EXPIRY_MS = 30 * 60_000 // after this the computer is probably in deep sleep: open its lid
  const waking = sleep.wakeAt !== null && Date.now() - sleep.wakeAt < WAKE_EXPIRY_MS
  const wake = () => {
    socket.current?.sendPlain('wake')
    setSleep({ asleep: sleep.asleep, wakeAt: Date.now(), error: '' })
  }
  const paired = !guest && phase !== 'unpaired' && phase !== 'loading'

  shortcuts.current = { KeyF: () => void fullScreen(), KeyM: toggleSound, KeyZ: () => toggleZoom(), KeyK: () => toggleChat(), KeyE: () => toggleFiles() }
  const quality = phase === 'live' ? connection(sample) : 'unknown'
  const toggleZoom = () => {
    setActualSize(!actualSize)
    setPref(ZOOM, !actualSize)
  }
  const curtainUsable = snap.policy.fullAccess && !snap.policy.paused && (snap.curtain.available || snap.curtain.on)
  const toggleCurtain = () => void socket.current?.send('curtain.set', { on: !snap.curtain.on })
  const lockedHint = 'This PC is locked. Unlock it at the PC, or with the Lapwing app on an Android phone (⋯ → Unlock from phone).'
  const statusLine =
    phase === 'offline'
      ? waking ? 'Waking…' : sleep.asleep ? 'Asleep' : 'Computer offline'
      : phase === 'unpaired'
        ? 'Not paired with this phone'
        : phase === 'waiting' || phase === 'ended' || phase === 'error'
          ? ''
          : phase !== 'live'
            ? 'Connecting…'
            : statusText(snap.agentState, snap.agentDetail) || '🔒 Online · end-to-end encrypted'
  const item = (label: string, onClick: () => void, disabled = false) => (
    <button
      role="menuitem"
      disabled={disabled}
      onClick={() => {
        setMenu(false)
        onClick()
      }}
    >
      {label}
    </button>
  )

  return (
    <div className={`session ${phone ? 'phone' : ''} ${touchView ? 'touch-view' : ''}`} ref={root}>
      <header className="toolbar">
        {guest ? (
          <button onClick={guest.onLeave} title="Stop watching">
            Leave
          </button>
        ) : (
          <IconButton name="back" label="Back to your computers" onClick={() => go('/')} className="back-btn" />
        )}
        {phone ? (
          <div className="bar-title">
            <strong>{name}</strong>
            {statusLine && <span>{statusLine}</span>}
          </div>
        ) : (
          <strong className="name">{name}</strong>
        )}
        {guest && guestUntil > 0 && phase !== 'ended' && (
          <span className="muted small guest-left">
            {Math.max(0, Math.ceil((guestUntil - Date.now() / 1000) / 60))} min left
          </span>
        )}
        {phase === 'live' && !phone && (
          <span className="quality" title={`${QUALITY_TEXT[quality]}${sample ? ` (${describeQuality(sample)})` : ''}`}>
            <span className={`dot ${quality}`} />
            <span className="sr-only">{QUALITY_TEXT[quality]}</span>
          </span>
        )}
        <div className="spacer" />
        {phase === 'live' && !phone && (
          <>
            {watchOnly ? null : <button
              className={`control-btn ${control.on ? 'on' : ''}`}
              disabled={!canControl}
              onClick={() => (touch && !control.on ? openTouchView(true) : toggleControl())}
              title={canControl ? 'Click and type on the computer (Ctrl+Alt+Shift+C)' : 'This browser may not control this computer'}
            >
              <Icon name="cursor" />
              {control.on ? 'Stop control' : 'Take control'}
            </button>}
            {curtainUsable && (
              <IconButton
                name="curtain"
                label={snap.curtain.on
                  ? 'Curtain on: the computer\u2019s own screen is black and its keyboard and mouse are blocked. Click to show it again'
                  : 'Privacy curtain: black out the computer\u2019s own screen and block its keyboard and mouse'}
                onClick={toggleCurtain}
                on={snap.curtain.on}
              />
            )}
            <IconButton name={sound ? 'sound' : 'soundOff'} label={sound ? 'Mute the computer\u2019s sound' : 'Play the computer\u2019s sound'} onClick={toggleSound} on={sound} />
            <IconButton name={actualSize ? 'zoomFit' : 'zoomActual'} label={actualSize ? 'Fit to the window' : 'Actual size (sharper, scrolls)'} onClick={toggleZoom} />
            <IconButton name={isFull ? 'exitFullscreen' : 'fullscreen'} label={isFull ? 'Leave full screen (Esc)' : 'Full screen'} onClick={fullScreen} on={isFull} />
          </>
        )}
        {paired && (
          <>
            {phone ? (
              <IconButton
                name={showScreen ? 'video' : 'videoOff'}
                label={showScreen ? 'Hide the screen' : 'Show the screen'}
                onClick={() => {
                  setShowScreen(!showScreen)
                  setPref(SHOW_SCREEN, !showScreen)
                }}
              />
            ) : (
              <>
                <span className="chat-btn">
                  <IconButton name="chat" label="Chat with the agent" onClick={toggleChat} on={chatOpen} />
                  {snap.approval && <span className="badge" aria-label="Waiting for your OK" />}
                </span>
                <IconButton name="folder" label="Files on the computer" onClick={toggleFiles} on={filesOpen} />
              </>
            )}
            <div className="menu-wrap" ref={menuBox}>
              <IconButton name="more" label="More" onClick={() => setMenu(!menu)} on={menu} />
              {menu && (
                <div className="menu" role="menu">
                  {phone && item('Files on the computer', toggleFiles)}
                  <div className="menu-title">Clipboard</div>
                  {item('Paste my clipboard on the computer', () => void sendClipboard(true), snap.policy.paused)}
                  {item('Copy my clipboard to the computer', () => void sendClipboard(false), snap.policy.paused)}
                  {item('Get the computer\u2019s clipboard', () => void socket.current?.send('clipboard.get', {}), snap.policy.paused)}
                  {!phone && <>
                  <div className="menu-title">Keyboard</div>
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={exact}
                      onChange={(e) => {
                        setExact(e.target.checked)
                        setPref(EXACT, e.target.checked)
                      }}
                    />
                    Send keys exactly as pressed (no {viewerIsMac ? '⌘ → Ctrl' : 'Ctrl → ⌘'} swap)
                  </label>
                  {systemShortcuts(targetIsMac).map((k) => (
                    <span key={k.label}>{item(k.label, () => send({ t: 'key', k: k.k, mods: k.mods }), !control.on)}</span>
                  ))}
                  {item('Keyboard shortcuts…', () => setHelp(true))}
                  </>}
                  <div className="menu-title">This computer</div>
                  {item('Wake the display', () => void socket.current?.send('system.wake', {}), phase === 'offline' || snap.policy.paused)}
                  {item('Lock it', () => (phone ? setConfirmLock(true) : void socket.current?.send('system.lock', {})), phase === 'offline' || snap.policy.paused)}
                  {item(snap.models.known && snap.models.cloud ? `AI model: ${snap.models.label}…` : 'AI model…', () => setShowModels(true), phase === 'offline')}
                  {item('Permissions…', () => setShowRules(true))}
                  {phase === 'live' && sample && <div className="menu-note">{QUALITY_TEXT[quality]}: {describeQuality(sample)}</div>}
                </div>
              )}
            </div>
          </>
        )}
      </header>
      <div className="body">
        <div
          ref={stage}
          className={`stage ${control.on ? 'controlling' : ''} ${actualSize && !touch ? 'actual' : ''} ${phone && !showScreen && !touchView && paired ? 'hidden' : ''}`}
          tabIndex={touchView ? undefined : 0}
          onClick={phone && phase === 'live' && !touchView ? () => openTouchView() : undefined}
          onDoubleClick={(e) => control.on && e.preventDefault()}
        >
          <video ref={videoEl} autoPlay playsInline muted />
          <audio ref={audioEl} autoPlay />
          {phone && phase === 'live' && !touchView && (
            <>
              <button
                className="round corner-left"
                aria-label={sound ? 'Mute the computer’s sound' : 'Play the computer’s sound'}
                onClick={(e) => {
                  e.stopPropagation()
                  toggleSound()
                }}
              >
                <Icon name={sound ? 'sound' : 'soundOff'} size={22} />
              </button>
              <button className="round corner-right" aria-label="Full screen and control">
                <Icon name="expand" size={22} />
              </button>
            </>
          )}
          {phase !== 'live' && lastPicture && <img className="connecting-pic" src={lastPicture} alt="" />}
          {status && !(phone && phase === 'unpaired') && <div className="overlay">{status}</div>}
          {phone && phase === 'unpaired' && (
            <div className="away">
              <h2>Not paired</h2>
              <p>{note || 'On the computer, open Lapwing → Devices → Pair a browser…, then scan the code it shows.'}</p>
              <button className="primary" onClick={() => setPairing(true)}>
                Scan pairing code
              </button>
            </div>
          )}
          {phase === 'offline' && (
            <div className="away">
              <Icon name="power" size={28} />
              <h2>{name || 'The computer'} is {sleep.asleep ? 'asleep' : 'offline'}</h2>
              {sleep.error ? (
                <p className="muted">{sleep.error}</p>
              ) : waking ? (
                <p className="muted">
                  Waking it… A sleeping computer checks in every few minutes, so this can take a little while. If it doesn’t wake
                  within half an hour, it’s in deep sleep: open its lid or press a key there.
                </p>
              ) : sleep.asleep ? (
                <p className="muted">It went to sleep. Lapwing can wake it the next time it checks in.</p>
              ) : (
                <p className="muted">It isn’t connected. It may be switched off, have no internet, or Lapwing isn’t running there.</p>
              )}
              {sleep.asleep && !waking && (
                <button className="primary" onClick={wake}>
                  Wake it
                </button>
              )}
            </div>
          )}
          {phase === 'live' && control.locked && !touchView && (
            <div className="banner">{touch ? lockedHint : 'This PC is locked. Unlock it from your phone (Lapwing app → ⋯ → Unlock), or at the PC.'}</div>
          )}
          {reconnecting && <div className="overlay small">Reconnecting…</div>}
          {phase === 'live' && soundBlocked && sound && (
            <button
              className="chip"
              onClick={(e) => {
                e.stopPropagation()
                void audioEl.current?.play().then(() => setSoundBlocked(false), () => {})
              }}
            >
              {touch ? 'Tap' : 'Click'} to turn on sound
            </button>
          )}
          {phase === 'live' && control.on && !control.trusted && !touchView && (
            <div className="banner">Allow Lapwing under Privacy &amp; Security → Accessibility on the Mac, or clicks won't arrive.</div>
          )}
          {phase === 'live' && !watchOnly && !canControl && !control.locked && !touchView && (
            <div className="banner">This browser can't control this computer (its permission rules).</div>
          )}
        </div>
        {paired && filesOpen && (
          <FilesPanel deviceId={deviceId} browse={browse} files={files} state={state} onClose={toggleFiles} />
        )}
        {phone && paired && snap.models.known && !snap.models.cloud && !touchView && (
          <button className="no-model" onClick={() => setShowModels(true)}>
            <strong>No AI model is set up on the computer</strong>
            <span>{snap.models.hint}</span>
          </button>
        )}
        {paired && (phone || chatOpen) && (
          <ChatPanel
            phone={phone}
            ready={phase !== 'offline'}
            state={state}
            files={files}
            onClose={toggleChat}
            onTakeControl={() => {
              if (touch) openTouchView(canControl)
              else if (!controlRef.current.on && canControl) toggleControl()
            }}
          />
        )}
      </div>
      {touchView && (
        <TouchView
          stage={stage}
          video={videoEl}
          control={control}
          canControl={canControl && phase === 'live'}
          watchOnly={watchOnly}
          targetIsMac={targetIsMac}
          send={send}
          onToggleControl={toggleControl}
          onClose={() => history.back()}
          sound={sound}
          onToggleSound={toggleSound}
          curtain={curtainUsable ? { on: snap.curtain.on, toggle: toggleCurtain } : null}
          onClipboard={
            guest || snap.policy.paused
              ? null
              : (what) => (what === 'get' ? void socket.current?.send('clipboard.get', {}) : void sendClipboard(what === 'paste'))
          }
          warning={
            phase !== 'live'
              ? ''
              : control.locked
                ? lockedHint
                : control.on && !control.trusted
                  ? 'Clicks and typing are blocked until you allow Lapwing on the Mac: System Settings → Privacy & Security → Accessibility.'
                  : !watchOnly && !canControl
                    ? 'This phone can’t control this computer (its permission rules).'
                    : ''
          }
          stats={sample ? describeQuality(sample) : ''}
          approval={snap.approval}
          state={state}
        />
      )}
      {snap.approval && !touchView && <ApprovalDialog a={snap.approval} state={state} />}
      {showModels && <ModelsDialog m={snap.models} state={state} onClose={() => setShowModels(false)} />}
      {pairing && <PairDialog onClose={() => setPairing(false)} />}
      {confirmLock && (
        <Confirm
          title={`Lock ${name}?`}
          body={
            targetIsMac
              ? 'To unlock it from here you’ll type its password yourself in Take control. Lapwing never stores it.'
              : 'A locked PC can’t be unlocked from this phone’s browser: you’ll need to be at the PC, or use the Android app.'
          }
          action="Lock"
          onConfirm={() => void socket.current?.send('system.lock', {})}
          onClose={() => setConfirmLock(false)}
        />
      )}
      {copyText && (
        <Dialog title="The computer’s clipboard" onClose={() => setCopyText('')}>
          <pre className="args selectable">{copyText}</pre>
          <div className="actions">
            <button onClick={() => setCopyText('')}>Close</button>
            <button
              className="primary"
              onClick={() => {
                navigator.clipboard.writeText(copyText).then(
                  () => state.notice('Copied to your phone'),
                  () => state.notice('Your phone didn’t allow copying.'),
                )
                setCopyText('')
              }}
            >
              Copy
            </button>
          </div>
        </Dialog>
      )}
      {showRules && <PermissionsDialog p={snap.policy} onClose={() => setShowRules(false)} />}
      <Toast state={state} />
      {help && (
        <Dialog title="Keyboard shortcuts" onClose={() => setHelp(false)}>
          <dl className="shortcuts">
            {(
              [
                ['Ctrl+Alt+Shift+C', 'Take control, or stop'],
                ['Ctrl+Alt+Shift+F', 'Full screen, or leave it (Esc also leaves)'],
                ['Ctrl+Alt+Shift+M', 'Sound on or off'],
                ['Ctrl+Alt+Shift+Z', 'Fit to the window, or actual size'],
                ['Ctrl+Alt+Shift+K', 'Show or hide the chat'],
                ['Ctrl+Alt+Shift+E', 'Show or hide the files'],
                [viewerIsMac ? '⌘C / ⌘V' : 'Ctrl+C / Ctrl+V', 'While controlling: copy there and paste here, and the other way'],
                ['?', 'This list (when not controlling)'],
              ] as const
            ).map(([k, what]) => (
              <span key={k} className="contents">
                <dt>
                  <kbd>{k}</kbd>
                </dt>
                <dd>{what}</dd>
              </span>
            ))}
          </dl>
          <div className="actions">
            <button className="primary" onClick={() => setHelp(false)}>
              Done
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}

const preview = (s: string) => {
  const one = s.replace(/\s+/g, ' ').trim()
  return one.length <= 40 ? one : `${one.slice(0, 40)}…`
}
