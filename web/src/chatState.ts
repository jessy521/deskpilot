/**
 * What one computer's session shows besides the screen: the chat with the agent, its tool steps, approvals,
 * files, the clipboard and this browser's permission rules. Mirrors the phone's SessionController
 * (mobile/lib/features/chat/session_controller.dart); messages are the ones in docs/PROTOCOL.md.
 *
 * A plain store (subscribe/snapshot) so React can render it and tests can drive it without a page.
 */
import type { FileItem } from './files'

export type Sender = 'user' | 'agent' | 'system'

export interface ChatMessage {
  kind: 'message'
  id: number
  sender: Sender
  text: string
  options: string[]
  handover?: string
}

export interface ToolEvent {
  kind: 'tool'
  id: number
  callId: string
  name: string
  args: Record<string, unknown>
  risk: string
  ok?: boolean
  summary?: string
}

export interface FileEvent {
  kind: 'file'
  id: number
  file: FileItem
}

export type TimelineItem = ChatMessage | ToolEvent | FileEvent

export interface Approval {
  callId: string
  name: string
  args: Record<string, unknown>
  risk: string
  reason: string
}

export interface FolderRule {
  level: string
  delete?: boolean
}
export interface AppRule {
  level: string
  name?: string
}

export interface Policy {
  known: boolean
  fullAccess: boolean
  paused: boolean
  pausedReason: string
  preset: string
  folders: Record<string, FolderRule>
  apps: Record<string, AppRule>
  appsDefault: string
  can: Record<string, boolean>
}

export const UNKNOWN_POLICY: Policy = {
  known: false,
  fullAccess: true,
  paused: false,
  pausedReason: '',
  preset: '',
  folders: {},
  apps: {},
  appsDefault: 'write',
  can: {},
}

/** Whether the rules allow something (chat, watch, take_over, send_files, shell); allowed until known. */
export const allows = (p: Policy, what: string) => p.can[what] ?? true

export function policyFrom(p: Record<string, unknown>): Policy {
  const obj = (v: unknown) => (v && typeof v === 'object' ? (v as Record<string, unknown>) : {})
  const folders: Record<string, FolderRule> = {}
  for (const [k, v] of Object.entries(obj(p.folders))) {
    folders[k] = typeof v === 'string' ? { level: v } : { level: String(obj(v).level ?? 'none'), delete: obj(v).delete === true }
  }
  const apps: Record<string, AppRule> = {}
  for (const [k, v] of Object.entries(obj(p.apps))) {
    apps[k] = typeof v === 'string' ? { level: v } : { level: String(obj(v).level ?? 'none'), name: String(obj(v).name ?? '') }
  }
  const can: Record<string, boolean> = {}
  for (const [k, v] of Object.entries(obj(p.can))) can[k] = v === true
  return {
    known: true,
    fullAccess: p.full_access === true,
    paused: p.paused === true,
    pausedReason: String(p.paused_reason ?? ''),
    preset: String(p.preset ?? ''),
    folders,
    apps,
    appsDefault: String(p.apps_default ?? 'none'),
    can,
  }
}

/** The AI model the computer uses (desktop agent/models.py): the main one and what it can switch to. */
export interface Models {
  known: boolean
  main: string | null
  label: string
  /** a model with a key is set up (otherwise the agent can't answer) */
  cloud: boolean
  hint: string
  options: { model: string; label: string; note: string; vision: boolean; ready: boolean }[]
}
export const UNKNOWN_MODELS: Models = { known: false, main: null, label: '', cloud: true, hint: '', options: [] }

export function modelsFrom(p: Record<string, unknown>): Models {
  const main = (p.main && typeof p.main === 'object' ? p.main : {}) as Record<string, unknown>
  return {
    known: true,
    main: typeof main.model === 'string' ? main.model : null,
    label: String(main.label ?? 'None'),
    cloud: p.cloud !== false,
    hint: String(p.hint ?? ''),
    options: (Array.isArray(p.options) ? p.options : [])
      .filter((o) => o && typeof o === 'object')
      .map((o: Record<string, unknown>) => ({
        model: String(o.model ?? ''),
        label: String(o.label ?? ''),
        note: String(o.note ?? ''),
        vision: o.vision === true,
        ready: o.ready === true,
      })),
  }
}

export interface Snapshot {
  timeline: TimelineItem[]
  agentState: string
  agentDetail: string
  approval: Approval | null
  policy: Policy
  notice: { text: string; n: number } | null
  /** Privacy curtain (desktop curtain.py): the computer's own monitor black and its keyboard/mouse blocked. */
  curtain: { on: boolean; available: boolean }
  models: Models
  version: number
}

type Send = (type: string, payload: Record<string, unknown>) => void

export class SessionState {
  private items: TimelineItem[] = []
  private tools = new Map<string, ToolEvent>()
  private streaming: ChatMessage | null = null
  private nextId = 1
  /** Newest numbered message (`seq`) from the computer: after a reconnect, ask for what came after it. */
  lastSeq: number | null = null
  private snap: Snapshot
  private listeners = new Set<() => void>()
  private send: Send
  /** Messages for file transfers (`file.*`), handled by files.ts. */
  onFile: (type: string, payload: Record<string, unknown>) => void = () => {}
  /** Until then, clipboard errors aren't shown (an automatic copy after Ctrl+C, where "no text" is normal). */
  quietClipboardUntil = 0
  /** Text that arrived from the computer's clipboard. */
  onClipboard: (text: string) => void = () => {}

  constructor(send: Send) {
    this.send = send
    this.snap = { timeline: [], agentState: 'idle', agentDetail: '', approval: null, policy: UNKNOWN_POLICY, notice: null,
      curtain: { on: false, available: true }, models: UNKNOWN_MODELS, version: 0 }
  }

  subscribe = (l: () => void) => {
    this.listeners.add(l)
    return () => this.listeners.delete(l)
  }
  snapshot = () => this.snap

  private changed(patch: Partial<Snapshot> = {}) {
    this.snap = { ...this.snap, ...patch, timeline: [...this.items], version: this.snap.version + 1 }
    this.listeners.forEach((l) => l())
  }

  get busy() {
    return this.snap.agentState !== 'idle'
  }

  // ---- outgoing ----
  /** Connected (again): ask for what this browser missed, then the agent's status and any waiting approval. */
  catchUp() {
    this.send('session.sync', { after: this.lastSeq })
  }

  sendText(text: string) {
    const t = text.trim()
    if (!t) return
    this.add({ kind: 'message', id: this.nextId++, sender: 'user', text: t, options: [] })
    this.send('chat.user', { text: t })
    this.changed()
  }

  cancel() {
    this.send('agent.cancel', {})
  }

  setModel(model: string) {
    this.send('models.set', { model })
  }

  respond(approved: boolean, remember = false) {
    const a = this.snap.approval
    if (!a) return
    this.send('approval.response', { call_id: a.callId, approved, remember })
    this.changed({ approval: null })
  }

  private voice = new Map<string, { resolve: (t: string) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> }>()

  /** Sends a recorded clip (WAV, base64) to the computer to turn into text; resolves with the text. */
  transcribe(audioBase64: string, mime = 'audio/wav', context = ''): Promise<string> {
    const id = crypto.randomUUID()
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.voice.delete(id)
        reject(new Error('the computer didn\u2019t answer'))
      }, 60_000)
      this.voice.set(id, { resolve, reject, timer })
      this.send('voice.transcribe', { id, audio: audioBase64, mime, context })
    })
  }

  notice(text: string) {
    this.changed({ notice: { text, n: (this.snap.notice?.n ?? 0) + 1 } })
  }

  addFile(file: FileItem) {
    this.add({ kind: 'file', id: this.nextId++, file })
    this.changed()
  }

  fileChanged() {
    this.changed()
  }

  private add(item: TimelineItem) {
    this.items.push(item)
  }

  // ---- incoming (already decrypted) ----
  apply(type: string, p: Record<string, unknown>) {
    // first: a file chunk's `seq` is its chunk number, not the computer's message number
    if (type.startsWith('file.')) {
      this.onFile(type, p)
      return
    }
    const seq = p.seq
    if (typeof seq === 'number') {
      if (this.lastSeq !== null && seq <= this.lastSeq) return // already have it (sent again while catching up)
      this.lastSeq = seq
    }
    switch (type) {
      case 'session.synced': {
        const s = p.seq
        if (typeof s === 'number' && (this.lastSeq === null || s > this.lastSeq)) this.lastSeq = s
        return
      }
      case 'chat.agent.delta': {
        if (!this.streaming) {
          this.streaming = { kind: 'message', id: this.nextId++, sender: 'agent', text: '', options: [] }
          this.add(this.streaming)
        }
        this.streaming.text += String(p.text ?? '')
        break
      }
      case 'chat.agent.done': {
        const text = String(p.text ?? '')
        let msg = this.streaming
        if (!msg && (text || p.options || p.handover)) {
          msg = { kind: 'message', id: this.nextId++, sender: 'agent', text, options: [] }
          this.add(msg)
        }
        if (msg) {
          // the final message has the whole answer (repairs text lost in a drop); a shorter one ("Stopped.")
          // keeps what streamed
          if (text.length >= msg.text.length) msg.text = text
          msg.options = Array.isArray(p.options) ? p.options.map(String) : []
          msg.handover = typeof p.handover === 'string' ? p.handover : undefined
        }
        this.streaming = null
        break
      }
      case 'agent.status': {
        const state = String(p.state ?? 'idle')
        if (state !== 'thinking') this.streaming = null // new text after a tool = new bubble
        this.changed({ agentState: state, agentDetail: String(p.detail ?? '') })
        return
      }
      case 'tool.call': {
        const t: ToolEvent = {
          kind: 'tool',
          id: this.nextId++,
          callId: String(p.call_id),
          name: String(p.name),
          args: (p.args as Record<string, unknown>) ?? {},
          risk: String(p.risk ?? 'low'),
        }
        this.tools.set(t.callId, t)
        this.add(t)
        break
      }
      case 'tool.result': {
        const t = this.tools.get(String(p.call_id))
        if (t) {
          t.ok = typeof p.ok === 'boolean' ? p.ok : undefined
          t.summary = String(p.summary ?? '')
        }
        break
      }
      case 'approval.request':
        this.changed({
          approval: {
            callId: String(p.call_id),
            name: String(p.name),
            args: (p.args as Record<string, unknown>) ?? {},
            risk: String(p.risk ?? 'high'),
            reason: String(p.reason ?? ''),
          },
        })
        return
      case 'clipboard.text': {
        const text = String(p.text ?? '')
        if (text) this.onClipboard(text)
        return
      }
      case 'clipboard.status': {
        const err = typeof p.error === 'string' ? p.error : ''
        if (Date.now() < this.quietClipboardUntil && p.ok !== true) return
        if (p.ok !== true) this.notice(err || 'Couldn’t use the computer’s clipboard.')
        else if (err) this.notice(err)
        else this.notice(p.action === 'paste' ? 'Pasted on the computer' : 'Sent to the computer’s clipboard')
        return
      }
      case 'voice.text': {
        const v = this.voice.get(String(p.id))
        if (!v) return
        this.voice.delete(String(p.id))
        clearTimeout(v.timer)
        if (typeof p.error === 'string' && p.error) v.reject(new Error(p.error))
        else v.resolve(String(p.text ?? ''))
        return
      }
      case 'system.status': {
        // the answer to Lock or Wake display (a plain status check shows nothing)
        const locked = p.locked === true
        if (p.action === 'lock') this.notice(locked ? 'Locked the computer' : 'Couldn\u2019t lock the computer')
        else if (p.action === 'wake')
          this.notice(locked ? 'The screen is on; it\u2019s locked (unlock it there, or from your phone)' : 'The screen is on')
        return
      }
      case 'policy.state':
        this.changed({ policy: policyFrom(p) })
        return
      case 'models.state':
        this.changed({ models: modelsFrom(p) })
        if (typeof p.message === 'string' && p.message) this.notice(p.message)
        return
      case 'curtain.state': {
        const was = this.snap.curtain.on
        const curtain = { on: p.on === true, available: p.available !== false }
        this.changed({ curtain })
        if (typeof p.message === 'string' && p.message) this.notice(p.message)
        else if (curtain.on !== was)
          this.notice(curtain.on ? 'Curtain on: the computer\u2019s screen is black and its keyboard is blocked'
            : 'Curtain off: the computer\u2019s screen shows again')
        return
      }
      case 'error':
        this.add({ kind: 'message', id: this.nextId++, sender: 'system', text: String(p.message ?? 'Error'), options: [] })
        break
      default:
        return
    }
    this.changed()
  }
}
