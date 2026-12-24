import { type DragEvent, type FormEvent, type KeyboardEvent, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { type FileItem, type FileTransfers, humanSize } from './files'
import { allows, type Approval, type Policy, type SessionState, type TimelineItem } from './chatState'
import { renderMarkdown } from './markdown'
import { Icon } from './icons'
import { canAsk } from './notify'
import { base64, MAX_SECONDS, Recording } from './voice'
import { prefs } from './prefs'
import { isTouch } from './device'
import { toolLabel } from './toolLabel'

/** The chat with the agent beside the screen: messages, tool steps, files, and the box to write in. */
export function ChatPanel({
  state,
  files,
  onTakeControl,
  onClose,
  phone = false,
  ready = true,
}: {
  state: SessionState
  files: FileTransfers
  onTakeControl: () => void
  onClose: () => void
  /** under the screen, as in the phone app: no header (the page's own bar shows the status), round buttons */
  phone?: boolean
  /** the computer can be reached (phone layout: the box is off while it can't) */
  ready?: boolean
}) {
  const snap = useSyncExternalStore(state.subscribe, state.snapshot)
  const [text, setText] = useState('')
  const [dragging, setDragging] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const canChat = allows(snap.policy, 'chat') && !snap.policy.paused
  const canSend = allows(snap.policy, 'send_files') && !snap.policy.paused

  // voice: hold the mic (or click to start, click to stop); the text lands in the box to edit and send
  const [voice, setVoice] = useState<{ phase: 'idle' | 'recording' | 'working'; seconds: number }>({ phase: 'idle', seconds: 0 })
  const recording = useRef<Recording | null>(null)
  const ticker = useRef<ReturnType<typeof setInterval> | undefined>(undefined)
  async function startVoice() {
    if (recording.current) return
    const r = new Recording()
    recording.current = r
    r.onLimit = () => void stopVoice()
    try {
      await r.start()
      const began = Date.now()
      setVoice({ phase: 'recording', seconds: 0 })
      ticker.current = setInterval(() => setVoice({ phase: 'recording', seconds: Math.round((Date.now() - began) / 1000) }), 500)
    } catch {
      recording.current = null
      setVoice({ phase: 'idle', seconds: 0 })
      state.notice('No microphone, or this browser didn\u2019t allow it. Allow the microphone for Lapwing in the site settings.')
    }
  }
  async function stopVoice() {
    const r = recording.current
    if (!r) return
    recording.current = null
    clearInterval(ticker.current)
    setVoice({ phase: 'working', seconds: 0 })
    const wav = await r.stop()
    if (wav.length < 16000) {
      // under half a second: nothing worth sending
      setVoice({ phase: 'idle', seconds: 0 })
      return
    }
    try {
      const said = (await state.transcribe(base64(wav), 'audio/wav', text)).trim()
      if (said) setText((t) => (t.trim() ? `${t.trimEnd()} ${said}` : said))
    } catch (e) {
      state.notice(`Couldn\u2019t turn it into text: ${(e as Error).message}`)
    } finally {
      setVoice({ phase: 'idle', seconds: 0 })
    }
  }
  useEffect(() => () => {
    clearInterval(ticker.current)
    recording.current?.cancel()
  }, [])

  // keep the newest message in view
  useEffect(() => {
    const el = list.current
    if (el) el.scrollTop = el.scrollHeight
  }, [snap.version])

  function submit(e?: FormEvent) {
    e?.preventDefault()
    if (!text.trim() || !canChat) return
    state.sendText(text)
    setText('')
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    e.stopPropagation() // typing here is for the agent, never take-over input
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    }
  }

  function drop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    if (!canSend) return
    for (const f of Array.from(e.dataTransfer.files)) void files.sendFile(f)
  }

  return (
    <aside
      className={`chat ${dragging ? 'dragging' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(canSend)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={drop}
    >
      {!phone && <header className="chat-head">
        <strong>Agent</strong>
        <span className="muted small">{statusText(snap.agentState, snap.agentDetail)}</span>
        <div className="spacer" />
        {snap.agentState !== 'idle' && (
          <button onClick={() => state.cancel()} title="Stop what the agent is doing">
            Stop
          </button>
        )}
        <button onClick={onClose} title="Hide the chat">
          ✕
        </button>
      </header>}
      <div
        className="timeline"
        ref={list}
        // tap or swipe the messages to hide the keyboard (an iPhone keyboard has no hide key)
        onClick={phone ? hideKeyboard : undefined}
        onTouchMove={phone ? hideKeyboard : undefined}
      >
        {snap.timeline.length === 0 && (
          <p className="muted small empty-chat">
            Ask the agent to do something on this computer, e.g. “find the largest files in Downloads”. It shows each
            step here and asks before anything risky.
          </p>
        )}
        {snap.timeline.map((item) => (
          <Item key={item.id} item={item} state={state} files={files} phone={phone} canTakeOver={allows(snap.policy, 'take_over')} onTakeControl={onTakeControl} />
        ))}
      </div>
      {snap.policy.paused ? (
        <p className="paused small">This browser is paused by its permission rules. Someone at the computer can resume it.</p>
      ) : !canChat ? (
        <p className="muted small" style={{ padding: '8px 12px' }}>
          This browser's rules on the computer don't include chatting with the agent.
        </p>
      ) : (
        <form className="composer" onSubmit={submit}>
          <button
            type="button"
            className="attach"
            disabled={!canSend || !ready}
            aria-label="Send a file to the computer"
            title={canSend ? 'Send a file to the computer (or drop it here)' : 'This browser may not send files'}
            onClick={() => fileInput.current?.click()}
          >
            {phone ? <Icon name="attach" size={22} /> : '＋'}
          </button>
          <input
            ref={fileInput}
            type="file"
            multiple
            hidden
            onChange={(e) => {
              for (const f of Array.from(e.target.files ?? [])) void files.sendFile(f)
              e.target.value = ''
            }}
          />
          <textarea
            rows={1}
            placeholder={voice.phase === 'recording' ? `Listening… ${voice.seconds}s (${phone ? 'tap' : 'click'} the mic to stop)` : voice.phase === 'working' ? 'Turning it into text…' : !phone ? 'Message the agent' : snap.agentState !== 'idle' ? 'Working… add to the task' : 'Ask your computer…'}
            enterKeyHint="send"
            disabled={!ready}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
          />
          <MicButton
            state={voice}
            onStart={startVoice}
            onStop={stopVoice}
          />
          {!phone ? (
            <button className="primary" disabled={!text.trim()}>
              Send
            </button>
          ) : snap.agentState !== 'idle' && !text.trim() ? (
            // while the computer works an empty box shows Stop; typing turns it back into Send
            <button key="stop" type="button" className="danger round-send" aria-label="Stop" onClick={() => state.cancel()}>
              <Icon name="stop" size={22} />
            </button>
          ) : (
            <button key="send" className="primary round-send" aria-label="Send" disabled={!text.trim() || !ready}>
              <Icon name="send" size={22} />
            </button>
          )}
        </form>
      )}
    </aside>
  )
}

const hideKeyboard = () => (document.activeElement as HTMLElement | null)?.blur?.()

export function statusText(state: string, detail: string): string {
  switch (state) {
    case 'thinking':
      return 'Thinking…'
    case 'running_tool':
      return detail ? `Working: ${detail}` : 'Working…'
    case 'waiting_approval':
      return 'Waiting for you'
    case 'error':
      return 'Something went wrong'
    default:
      return ''
  }
}

function Item({
  item,
  state,
  files,
  canTakeOver,
  onTakeControl,
  phone,
}: {
  phone: boolean
  item: TimelineItem
  state: SessionState
  files: FileTransfers
  canTakeOver: boolean
  onTakeControl: () => void
}) {
  if (item.kind === 'tool' && phone) {
    const label = toolLabel(item)
    return (
      <div className={`tool step ${item.ok === undefined ? 'running' : item.ok ? 'ok' : 'bad'}`}>
        <span className="mark" aria-label={item.ok === undefined ? 'Running' : item.ok ? 'Done' : 'Failed'}>
          {item.ok !== undefined && <Icon name={item.ok ? 'check' : 'close'} size={12} />}
        </span>
        <span className={item.name === 'run_shell' ? 'mono' : ''}>{item.ok === false && item.summary ? `${label} · ${item.summary}` : label}</span>
      </div>
    )
  }
  if (item.kind === 'tool') {
    const mark = item.ok === undefined ? '…' : item.ok ? '✓' : '✗'
    return (
      <div className={`tool ${item.ok === false ? 'bad' : ''}`}>
        <span className="mark">{mark}</span> <code>{item.name}</code>
        {item.summary && <span className="muted"> · {item.summary}</span>}
      </div>
    )
  }
  if (item.kind === 'file') return <FileCard f={item.file} onCancel={() => files.cancel(item.file.id)} />
  return (
    <div className={`msg ${item.sender}`}>
      {/* the agent writes Markdown (bold, lists, code): render it, like the phone app, instead of showing raw ** */}
      {item.sender === 'agent' ? (
        <div className="bubble md">{renderMarkdown(item.text)}</div>
      ) : (
        <div className="bubble">{item.text}</div>
      )}
      {(item.options.length > 0 || (item.handover && canTakeOver)) && (
        <div className="options">
          {item.handover && canTakeOver && (
            <button className="primary" onClick={onTakeControl} title={item.handover}>
              Take control
            </button>
          )}
          {item.options.map((o) => (
            <button key={o} onClick={() => state.sendText(o)}>
              {o}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** One transfer; `onCancel` adds a Cancel button while it's still moving. */
export function FileCard({ f, onCancel }: { f: FileItem; onCancel?: () => void }) {
  const verb = f.toComputer ? 'To the computer' : 'From the computer'
  return (
    <div className={`file ${f.state}`}>
      <div className="file-name">
        {f.toComputer ? '↑' : '↓'} {f.name} <span className="muted small">{humanSize(f.size)}</span>
      </div>
      {f.state === 'moving' || f.state === 'waiting' ? (
        <div className="file-progress">
          <progress max={1} value={f.progress} />
          {onCancel && (
            <button className="link small" onClick={onCancel} title="Stop this transfer">
              Cancel
            </button>
          )}
        </div>
      ) : f.state === 'failed' ? (
        <div className="error small">{f.error}</div>
      ) : f.toComputer ? (
        <div className="muted small">Saved on the computer{f.where ? `: ${f.where}` : ''}</div>
      ) : f.blob && canShare() ? (
        <button className="button primary" onClick={() => void share(f)}>
          Save / Share
        </button>
      ) : (
        <a className="button primary" href={f.where} download={f.name}>
          Save
        </a>
      )}
      <div className="muted small">{verb}</div>
    </div>
  )
}

/** Phones: the system's share sheet saves to Files or Photos (a Home Screen app on iOS can't download links). */
const canShare = () => isTouch() && !!navigator.canShare?.({ files: [new File([''], 'a.txt', { type: 'text/plain' })] })

/** Pictures and videos need their type for the share sheet to offer Photos. */
const TYPES: Record<string, string> = { jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', gif: 'image/gif', heic: 'image/heic',
  webp: 'image/webp', mp4: 'video/mp4', mov: 'video/quicktime', pdf: 'application/pdf', txt: 'text/plain' }

async function share(f: FileItem) {
  const type = TYPES[f.name.split('.').pop()?.toLowerCase() ?? ''] ?? 'application/octet-stream'
  const file = new File([f.blob!], f.name, { type })
  await navigator.share({ files: [file] }).catch(() => {}) // closed without choosing
}

/** The agent wants to do something risky: the person at the browser decides. */
export function ApprovalDialog({ a, state }: { a: Approval; state: SessionState }) {
  const [remember, setRemember] = useState(false)
  // the first time an approval shows while you're looking: offer to be notified when the tab is in the background
  const [offer, setOffer] = useState(() =>
    !isTouch() && canAsk({ enabled: prefs.get().notifications, permission: typeof Notification === 'undefined' ? 'denied' : Notification.permission }),
  )
  const args = Object.entries(a.args)
    .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)
    .join('\n')
  return (
    <div className="modal">
      <div className="sheet" role="dialog" aria-label="Approve this action">
        <h2>Allow this?</h2>
        <p>{a.reason || 'The agent wants to do something that needs your OK.'}</p>
        <div className="muted small">
          <code>{a.name}</code> · {a.risk} risk
        </div>
        {args && <pre className="args">{args}</pre>}
        <label className="check">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Don't ask again for this kind of action in this session
        </label>
        {offer && (
          <button
            className="link small notify-offer"
            onClick={() => {
              setOffer(false)
              void Notification.requestPermission()
            }}
          >
            Notify me when this tab is in the background, so the agent doesn’t wait unseen
          </button>
        )}
        <div className="actions">
          <button onClick={() => state.respond(false)}>Deny</button>
          <button className="primary" onClick={() => state.respond(true, remember)}>
            Allow
          </button>
        </div>
      </div>
    </div>
  )
}

const FOLDER_LEVELS: Record<string, string> = { none: 'Hidden', view: 'See names', read: 'Read', write: 'Change' }
const APP_LEVELS: Record<string, string> = { none: 'Hidden', view: 'See only', read: 'Open and read', write: 'Use fully' }
const PRESETS: Record<string, string> = { owner: 'Full access', trusted: 'Trusted', viewer: 'View only', guest: 'Guest', custom: 'Custom rules' }

/** This browser's rules on the computer, read-only (they're set there). */
export function PermissionsDialog({ p, onClose }: { p: Policy; onClose: () => void }) {
  const line = (what: string, ok: boolean) => (
    <li key={what} className={ok ? 'ok' : 'no'}>
      {ok ? '✓' : '✗'} {what}
    </li>
  )
  return (
    <div className="modal" onClick={onClose}>
      <div className="sheet" role="dialog" aria-label="Permissions" onClick={(e) => e.stopPropagation()}>
        <h2>Permissions on this computer</h2>
        <p className="muted">
          {!p.known
            ? 'Not received yet.'
            : p.paused
              ? `Paused. ${p.pausedReason}`
              : p.fullAccess
                ? 'Full access: every folder and app.'
                : `${PRESETS[p.preset] ?? 'Custom rules'}. Set on the computer; only someone there can give this browser more access.`}
        </p>
        {p.known && !p.fullAccess && !p.paused && (
          <>
            <h3>Folders</h3>
            <ul className="rules">
              {Object.keys(p.folders).length === 0 && <li className="muted">None</li>}
              {Object.entries(p.folders).map(([path, r]) => (
                <li key={path}>
                  <span className="mono">{path === '~' ? 'Home folder' : path}</span>
                  <span className="muted">
                    {FOLDER_LEVELS[r.level] ?? r.level}
                    {r.delete ? ' + delete' : ''}
                  </span>
                </li>
              ))}
            </ul>
            <h3>Apps</h3>
            <ul className="rules">
              {Object.entries(p.apps).map(([k, r]) => (
                <li key={k}>
                  <span>{r.name || k}</span>
                  <span className="muted">{APP_LEVELS[r.level] ?? r.level}</span>
                </li>
              ))}
              <li>
                <span>Other apps</span>
                <span className="muted">{APP_LEVELS[p.appsDefault] ?? p.appsDefault}</span>
              </li>
            </ul>
          </>
        )}
        <h3>This browser can</h3>
        <ul className="can">
          {line('Chat with the agent', allows(p, 'chat'))}
          {line('Watch the screen', allows(p, 'watch'))}
          {line('Take control (click and type)', allows(p, 'take_over'))}
          {line('Send files to the computer', allows(p, 'send_files'))}
          {line('Run commands and scripts', allows(p, 'shell'))}
        </ul>
        <p className="muted small">Only someone at the computer can change these, in Lapwing → Permissions.</p>
        <div className="actions">
          <button className="primary" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}

/** Short confirmations (clipboard, files) that fade after a few seconds. */
export function Toast({ state }: { state: SessionState }) {
  const snap = useSyncExternalStore(state.subscribe, state.snapshot)
  const [shown, setShown] = useState<string | null>(null)
  useEffect(() => {
    if (!snap.notice) return
    setShown(snap.notice.text)
    const t = setTimeout(() => setShown(null), 4000)
    return () => clearTimeout(t)
  }, [snap.notice])
  return shown ? <div className="toast">{shown}</div> : null
}

/** The mic: click to start and click to stop, or hold it down and let go to stop. */
function MicButton({
  state,
  onStart,
  onStop,
}: {
  state: { phase: 'idle' | 'recording' | 'working'; seconds: number }
  onStart: () => Promise<void>
  onStop: () => Promise<void>
}) {
  const pressedAt = useRef(0)
  const recording = state.phase === 'recording'
  return (
    <button
      type="button"
      className={`mic ${recording ? 'on recording' : ''}`}
      disabled={state.phase === 'working'}
      title={recording ? 'Stop and turn it into text' : `Speak instead of typing (up to ${MAX_SECONDS} s)`}
      aria-label={recording ? 'Stop recording' : 'Speak instead of typing'}
      aria-pressed={recording}
      onPointerDown={() => {
        pressedAt.current = Date.now()
        if (!recording) void onStart()
      }}
      onPointerUp={() => {
        // held for a while: letting go stops it; a quick click leaves it recording until the next click
        if (recording && Date.now() - pressedAt.current > 600) void onStop()
      }}
      onClick={() => {
        if (recording && Date.now() - pressedAt.current < 600) void onStop()
      }}
    >
      <Icon name="mic" />
    </button>
  )
}
