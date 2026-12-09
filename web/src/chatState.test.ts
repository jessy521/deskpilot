import { describe, expect, it } from 'vitest'
import { allows, type ChatMessage, policyFrom, SessionState, type ToolEvent } from './chatState'

function setup() {
  const sent: [string, Record<string, unknown>][] = []
  const s = new SessionState((t, p) => sent.push([t, p]))
  return { s, sent }
}

describe('SessionState', () => {
  it('streams an answer into one bubble and lets the final message repair it', () => {
    const { s } = setup()
    s.sendText('  zip my pdfs  ')
    s.apply('chat.agent.delta', { text: 'Zipping' })
    s.apply('chat.agent.delta', { text: ' now' })
    s.apply('chat.agent.done', { text: 'Zipping now. Done: pdfs.zip', options: ['Open it'], seq: 3 })
    const t = s.snapshot().timeline as ChatMessage[]
    expect(t.map((m) => [m.sender, m.text])).toEqual([
      ['user', 'zip my pdfs'],
      ['agent', 'Zipping now. Done: pdfs.zip'],
    ])
    expect(t[1].options).toEqual(['Open it'])
  })

  it('a tool step between texts starts a new bubble, and the result fills the step', () => {
    const { s } = setup()
    s.apply('chat.agent.delta', { text: 'Looking' })
    s.apply('agent.status', { state: 'running_tool', detail: 'list_dir' })
    s.apply('tool.call', { call_id: 'c1', name: 'list_dir', args: { path: '~' }, risk: 'low', seq: 1 })
    s.apply('tool.result', { call_id: 'c1', ok: true, summary: '12 items', seq: 2 })
    s.apply('agent.status', { state: 'thinking' })
    s.apply('chat.agent.delta', { text: 'Found them' })
    const t = s.snapshot().timeline
    expect(t.map((i) => i.kind)).toEqual(['message', 'tool', 'message'])
    expect((t[1] as ToolEvent).summary).toBe('12 items')
    expect(s.snapshot().agentState).toBe('thinking')
  })

  it('skips numbered messages it already has when catching up', () => {
    const { s, sent } = setup()
    s.apply('chat.agent.done', { text: 'one', seq: 5 })
    s.catchUp()
    expect(sent.at(-1)).toEqual(['session.sync', { after: 5 }])
    s.apply('chat.agent.done', { text: 'one', seq: 5 }) // sent again
    s.apply('chat.agent.done', { text: 'two', seq: 6 })
    expect((s.snapshot().timeline as ChatMessage[]).map((m) => m.text)).toEqual(['one', 'two'])
  })

  it('approvals: shown, answered once', () => {
    const { s, sent } = setup()
    s.apply('approval.request', { call_id: 'c9', name: 'run_shell', args: { command: 'ls' }, risk: 'high', reason: 'runs a command' })
    expect(s.snapshot().approval?.name).toBe('run_shell')
    s.respond(true, true)
    expect(sent.at(-1)).toEqual(['approval.response', { call_id: 'c9', approved: true, remember: true }])
    expect(s.snapshot().approval).toBeNull()
    s.respond(false)
    expect(sent).toHaveLength(1)
  })

  it('file messages go to the file handler, even with a seq', () => {
    const { s } = setup()
    const got: string[] = []
    s.onFile = (t) => got.push(t)
    s.apply('file.chunk', { id: 'f', seq: 99 })
    expect(got).toEqual(['file.chunk'])
    expect(s.lastSeq).toBeNull()
  })

  it('the rules and what they allow', () => {
    const { s } = setup()
    expect(allows(s.snapshot().policy, 'take_over')).toBe(true) // until known
    s.apply('policy.state', {
      preset: 'guest',
      full_access: false,
      paused: false,
      folders: { '~/Downloads/Lapwing': { level: 'write', delete: false } },
      apps: { 'com.spotify.client': { level: 'view', name: 'Spotify' } },
      apps_default: 'view',
      can: { chat: true, take_over: false, send_files: true },
    })
    const p = s.snapshot().policy
    expect(p.folders['~/Downloads/Lapwing'].level).toBe('write')
    expect(p.apps['com.spotify.client'].name).toBe('Spotify')
    expect(allows(p, 'take_over')).toBe(false)
    expect(allows(p, 'chat')).toBe(true)
    expect(policyFrom({ folders: { '~': 'read' } }).folders['~'].level).toBe('read')
  })

  it('the privacy curtain: state, and why it ended', () => {
    const { s } = setup()
    expect(s.snapshot().curtain).toEqual({ on: false, available: true })
    s.apply('curtain.state', { on: true, available: true })
    expect(s.snapshot().curtain.on).toBe(true)
    expect(s.snapshot().notice?.text).toMatch(/Curtain on/)
    s.apply('curtain.state', { on: false, available: true, message: 'The live screen ended, so the curtain is off and the computer is locked.' })
    expect(s.snapshot().curtain.on).toBe(false)
    expect(s.snapshot().notice?.text).toMatch(/locked/)
    s.apply('curtain.state', { on: false, available: false })
    expect(s.snapshot().curtain.available).toBe(false)
  })

  it('errors from the computer show in the chat', () => {
    const { s } = setup()
    s.apply('error', { code: 'paused', message: 'This phone is paused.' })
    expect((s.snapshot().timeline[0] as ChatMessage).sender).toBe('system')
  })
})

describe('computer status', () => {
  it('lock and wake answers become notices; a status check is silent', () => {
    const sent: unknown[] = []
    const s = new SessionState((t, p) => sent.push([t, p]))
    s.apply('system.status', { action: 'lock', locked: true })
    expect(s.snapshot().notice?.text).toBe('Locked the computer')
    s.apply('system.status', { action: 'wake', locked: true })
    expect(s.snapshot().notice?.text).toContain('locked')
    const n = s.snapshot().notice?.n
    s.apply('system.status', { action: 'status', locked: false })
    expect(s.snapshot().notice?.n).toBe(n)
  })
})

describe('voice', () => {
  it('sends the clip and resolves with the computer\u2019s text (or its error)', async () => {
    const sent: [string, Record<string, unknown>][] = []
    const s = new SessionState((t, p) => sent.push([t, p]))
    const text = s.transcribe('UklGRg==')
    const [type, p] = sent[0]
    expect(type).toBe('voice.transcribe')
    expect(p).toMatchObject({ audio: 'UklGRg==', mime: 'audio/wav' })
    s.apply('voice.text', { id: p.id, text: 'zip my pdfs' })
    await expect(text).resolves.toBe('zip my pdfs')
    const failed = s.transcribe('x')
    s.apply('voice.text', { id: sent[1][1].id, error: 'no AI key for voice' })
    await expect(failed).rejects.toThrow('no AI key')
  })
})
