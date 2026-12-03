import { afterEach, describe, expect, it } from 'vitest'
import { CHUNK, type FileItem, FileTransfers, humanSize, safeName } from './files'

const hex = (b: ArrayBuffer) => Array.from(new Uint8Array(b), (x) => x.toString(16).padStart(2, '0')).join('')
const unb64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0))
const randomBytes = (n: number) => {
  const out = new Uint8Array(n)
  for (let i = 0; i < n; i += 65536) crypto.getRandomValues(out.subarray(i, Math.min(n, i + 65536)))
  return out
}
const tick = () => new Promise((r) => setTimeout(r, 0))

/** Two FileTransfers wired back to back, through an optional filter (to drop messages). */
function pair(drop: (type: string, p: Record<string, unknown>) => boolean = () => false) {
  const items: FileItem[] = []
  let a!: FileTransfers
  let b!: FileTransfers
  // the "computer" side: accepts offers, acks chunks, checks the hash (as transfer.py does)
  const got = { parts: [] as Uint8Array[], next: 0, name: '' }
  const computer = (type: string, p: Record<string, unknown>) => {
    if (drop(type, p)) return
    queueMicrotask(async () => {
      if (type === 'file.offer') {
        got.name = String(p.name)
        a.handle('file.accept', { id: p.id })
      } else if (type === 'file.chunk') {
        if (p.seq === got.next) {
          got.parts.push(unb64(String(p.data)))
          got.next++
        }
        a.handle('file.ack', { id: p.id, seq: got.next - 1 })
      } else if (type === 'file.done') {
        const sha = hex(await crypto.subtle.digest('SHA-256', await new Blob(got.parts as BlobPart[]).arrayBuffer()))
        a.handle(sha === p.sha256 ? 'file.saved' : 'file.failed', { id: p.id, name: got.name, path: `~/Downloads/Lapwing/${got.name}` })
      }
    })
  }
  a = new FileTransfers(computer, (f) => items.push(f), () => {})
  b = new FileTransfers(() => {}, () => {}, () => {})
  return { a, b, items, got }
}

afterEach(() => {
  FileTransfers.resendAfterMs = 10_000
})

describe('files', () => {
  it('sends a file in acknowledged chunks; the computer saves it whole', async () => {
    const { a, items, got } = pair()
    const data = randomBytes(CHUNK * 3 + 100)
    const file = Object.assign(new Blob([data]), { name: 'report.pdf' })
    await a.sendFile(file)
    expect(items[0].state).toBe('done')
    expect(items[0].where).toBe('~/Downloads/Lapwing/report.pdf')
    expect(got.parts).toHaveLength(4)
    expect(hex(await new Blob(got.parts as BlobPart[]).arrayBuffer())).toBe(hex(data.buffer))
  })

  it('sends a lost chunk again', async () => {
    FileTransfers.resendAfterMs = 30
    let dropped = false
    const { a, items, got } = pair((t, p) => {
      if (t === 'file.chunk' && p.seq === 1 && !dropped) return (dropped = true)
      return false
    })
    const data = randomBytes(CHUNK * 3)
    await a.sendFile(Object.assign(new Blob([data]), { name: 'x.bin' }))
    expect(dropped).toBe(true)
    expect(items[0].state).toBe('done')
    expect(got.parts).toHaveLength(3)
  })

  it('refused by the computer (its rules)', async () => {
    const items: FileItem[] = []
    let t!: FileTransfers
    t = new FileTransfers((type, p) => {
      if (type === 'file.offer') queueMicrotask(() => t.handle('file.reject', { id: p.id, error: 'this device may not send files' }))
    }, (f) => items.push(f), () => {})
    await t.sendFile(Object.assign(new Blob(['hi']), { name: 'a.txt' }))
    expect(items[0].state).toBe('failed')
    expect(items[0].error).toContain('may not send files')
  })

  it('receives a file from the computer, checks it and offers it to save', async () => {
    const sent: [string, Record<string, unknown>][] = []
    const items: FileItem[] = []
    const t = new FileTransfers((type, p) => sent.push([type, p]), (f) => items.push(f), () => {})
    const data = randomBytes(CHUNK + 10)
    const b64 = (u: Uint8Array) => { let x = ''; for (const c of u) x += String.fromCharCode(c); return btoa(x) }
    t.handle('file.offer', { id: 'f1', name: '../../evil/notes.txt', size: data.length })
    expect(items[0].name).toBe('notes.txt')
    expect(sent[0]).toEqual(['file.accept', { id: 'f1' }])
    t.handle('file.chunk', { id: 'f1', seq: 0, data: b64(data.subarray(0, CHUNK)) })
    t.handle('file.chunk', { id: 'f1', seq: 1, data: b64(data.subarray(CHUNK)) })
    t.handle('file.done', { id: 'f1', sha256: hex(await crypto.subtle.digest('SHA-256', data)) })
    for (let i = 0; i < 20 && items[0].state !== 'done'; i++) await tick()
    expect(items[0].state).toBe('done')
    expect(items[0].where).toMatch(/^blob:/)
    expect(sent.at(-1)?.[0]).toBe('file.saved')
  })

  it('a damaged file is refused', async () => {
    const sent: [string, Record<string, unknown>][] = []
    const items: FileItem[] = []
    const t = new FileTransfers((type, p) => sent.push([type, p]), (f) => items.push(f), () => {})
    t.handle('file.offer', { id: 'f2', name: 'a.bin', size: 3 })
    t.handle('file.chunk', { id: 'f2', seq: 0, data: btoa('abc') })
    t.handle('file.done', { id: 'f2', sha256: '00' })
    for (let i = 0; i < 20 && items[0].state === 'moving'; i++) await tick()
    expect(items[0].state).toBe('failed')
    expect(sent.at(-1)?.[0]).toBe('file.failed')
  })

  it('names and sizes', () => {
    expect(safeName('..\\..\\x:y?.txt')).toBe('x_y_.txt')
    expect(safeName('...')).toBe('file')
    expect(humanSize(1536)).toBe('1.5 KB')
    expect(humanSize(5 * 1024 * 1024)).toBe('5.0 MB')
  })
})
