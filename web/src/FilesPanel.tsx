/**
 * The file browser panel beside the screen (design: docs/superpowers/specs/2026-12-09-file-browser-design.md).
 * Folders come straight from the computer (browse.ts); downloads and uploads are ordinary transfers (files.ts),
 * so they also show in the chat's timeline. Buttons appear only where this browser's folder rules allow.
 */
import { type DragEvent, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { type BrowseClient, breadcrumb, type Entry, joinName, type Listing, type Place, shortDate } from './browse'
import { FileCard } from './Chat'
import type { SessionState } from './chatState'
import { Dialog } from './Dialog'
import { type FileTransfers, humanSize } from './files'

const LAST = 'lapwing.files.last' // the folder open last time, per computer
const REFRESH_MS = 5000

export function FilesPanel({
  deviceId,
  browse,
  files,
  state,
  onClose,
}: {
  deviceId: string
  browse: BrowseClient
  files: FileTransfers
  state: SessionState
  onClose: () => void
}) {
  const snap = useSyncExternalStore(state.subscribe, state.snapshot)
  const [places, setPlaces] = useState<Place[]>([])
  const [listing, setListing] = useState<Listing | null>(null)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)
  const [ask, setAsk] = useState<null | { kind: 'mkdir' } | { kind: 'rename'; e: Entry } | { kind: 'trash'; e: Entry }>(null)
  const [menuFor, setMenuFor] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const wanted = useRef(new Set<string>()) // downloads asked for here: saved as soon as they arrive
  const shownFrom = useRef(snap.timeline.length) // transfers from now on are shown in the panel
  const paused = snap.policy.paused

  const open = useCallback(
    async (path: string, quiet = false) => {
      if (!quiet) {
        setBusy(true)
        setError('')
        setMenuFor(null)
      }
      try {
        const l = await browse.list(path)
        setListing(l)
        localStorage.setItem(`${LAST}.${deviceId}`, l.path)
      } catch (e) {
        if (!quiet) setError((e as Error).message)
      } finally {
        if (!quiet) setBusy(false)
      }
    },
    [browse, deviceId],
  )
  const reload = () => listing && void open(listing.path)

  // changes made at the computer show up by themselves: look again every few seconds while this tab is in view
  const here = listing?.path
  const idle = !ask && !menuFor && !busy
  useEffect(() => {
    if (!here || !idle) return
    const look = () => document.visibilityState === 'visible' && void open(here, true)
    const t = setInterval(look, REFRESH_MS)
    document.addEventListener('visibilitychange', look)
    return () => {
      clearInterval(t)
      document.removeEventListener('visibilitychange', look)
    }
  }, [here, idle, open])

  useEffect(() => {
    let gone = false
    ;(async () => {
      try {
        const ps = await browse.places()
        if (gone) return
        setPlaces(ps)
        const last = localStorage.getItem(`${LAST}.${deviceId}`)
        const start = last && ps.some((p) => last === p.path || last.startsWith(p.path)) ? last : ps[0]?.path
        if (start) await open(start)
        else {
          setBusy(false)
          setError('This browser’s rules on the computer don’t include any folders.')
        }
      } catch (e) {
        if (!gone) {
          setBusy(false)
          setError((e as Error).message)
        }
      }
    })()
    return () => {
      gone = true
    }
  }, [browse, deviceId, open])

  // a download asked for here: save it as soon as it has arrived
  const transfers = snap.timeline.slice(shownFrom.current).flatMap((t) => (t.kind === 'file' ? [t.file] : []))
  useEffect(() => {
    for (const f of transfers) {
      if (!f.toComputer && f.state === 'done' && f.where && wanted.current.has(f.name)) {
        wanted.current.delete(f.name)
        const a = document.createElement('a')
        a.href = f.where
        a.download = f.name
        a.click()
      }
    }
  })

  async function run(what: () => Promise<unknown>, after = true) {
    setError('')
    try {
      await what()
      if (after) reload()
    } catch (e) {
      setError((e as Error).message)
      if (/isn.t there any more/.test((e as Error).message)) reload()
    }
  }

  function download(e: Entry) {
    if (!listing) return
    wanted.current.add(e.name)
    void run(() => browse.get(joinName(listing.path, e.name)), false)
  }

  function upload(list: FileList | File[]) {
    if (!listing?.can.write) return
    const dir = listing.path
    for (const f of Array.from(list)) void files.sendFile(f, dir).then(() => listing.path === dir && reload())
  }

  function drop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    upload(e.dataTransfer.files)
  }

  const can = listing?.can ?? { read: false, write: false, delete: false }
  const crumbs = listing ? breadcrumb(listing.path, places) : []

  return (
    <aside
      className={`chat files ${dragging ? 'dragging' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(can.write && !paused)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={drop}
    >
      <header className="chat-head">
        <strong>Files</strong>
        <div className="spacer" />
        {can.write && !paused && (
          <>
            <button onClick={() => setAsk({ kind: 'mkdir' })} title="Make a folder here">
              New folder
            </button>
            <button onClick={() => fileInput.current?.click()} title="Upload files into this folder (or drop them here)">
              Upload
            </button>
          </>
        )}
        <button onClick={reload} disabled={!listing || busy} title="Refresh" aria-label="Refresh">
          ↻
        </button>
        <button onClick={onClose} title="Hide the files">
          ✕
        </button>
      </header>
      <input
        ref={fileInput}
        type="file"
        multiple
        hidden
        onChange={(e) => {
          upload(e.target.files ?? [])
          e.target.value = ''
        }}
      />
      {places.length > 1 && (
        <nav className="places">
          {places.map((p) => (
            <button key={p.path} className={`place ${crumbs[0]?.path === p.path ? "on" : ""}`} onClick={() => void open(p.path)}>
              {p.name}
            </button>
          ))}
        </nav>
      )}
      {listing && (
        <nav className="crumbs small">
          {listing.parent && (
            <button className="up" onClick={() => void open(listing.parent!)} title="Up one folder">
              ↑
            </button>
          )}
          {crumbs.map((c, i) => (
            <span key={c.path}>
              {i > 0 && <span className="muted"> › </span>}
              {i === crumbs.length - 1 ? <strong>{c.name}</strong> : <button className="link" onClick={() => void open(c.path)}>{c.name}</button>}
            </span>
          ))}
        </nav>
      )}
      {error && <p className="error small files-error">{error}</p>}
      {paused && <p className="paused small">This browser is paused by its permission rules. Someone at the computer can resume it.</p>}
      <div className="file-list" aria-busy={busy}>
        {busy && !listing && <p className="muted small empty-chat">Loading…</p>}
        {listing && listing.entries.length === 0 && <p className="muted small empty-chat">Nothing here.</p>}
        {listing?.entries.map((e) => (
          <div key={e.name} className={`file-row ${e.dir || can.read ? 'clickable' : ''}`}>
            <button
              className="file-open"
              disabled={!e.dir && !can.read}
              onClick={() => (e.dir ? void open(joinName(listing.path, e.name)) : download(e))}
              title={e.dir ? `Open ${e.name}` : can.read ? `Download ${e.name}` : 'This browser may only see names here'}
            >
              <span className="file-icon" aria-hidden>
                {e.dir ? '📁' : '📄'}
              </span>
              <span className="file-label">{e.name}</span>
              <span className="muted small file-meta">
                {e.dir ? '' : humanSize(e.size)} {shortDate(e.mtime)}
              </span>
            </button>
            {can.write && !paused && (
              <div className="row-actions">
                <button className="row-more" onClick={() => setMenuFor(menuFor === e.name ? null : e.name)} title="More" aria-label={`More for ${e.name}`}>
                  ⋯
                </button>
                {menuFor === e.name && (
                  <div className="menu row-menu" role="menu">
                    <button onClick={() => setAsk({ kind: 'rename', e })}>Rename…</button>
                    {can.delete && <button onClick={() => setAsk({ kind: 'trash', e })}>Move to Trash…</button>}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
        {listing?.more && <p className="muted small empty-chat">Only the first 1,000 items are shown.</p>}
      </div>
      {transfers.length > 0 && (
        <div className="file-transfers">
          {transfers.slice(-3).map((f) => (
            <FileCard key={f.id} f={f} onCancel={() => files.cancel(f.id)} />
          ))}
        </div>
      )}
      {ask && listing && (
        <AskDialog
          ask={ask}
          onCancel={() => setAsk(null)}
          onDone={(name) => {
            const a = ask
            setAsk(null)
            setMenuFor(null)
            if (a.kind === 'mkdir') void run(() => browse.mkdir(listing.path, name))
            else if (a.kind === 'rename') void run(() => browse.rename(joinName(listing.path, a.e.name), name))
            else void run(() => browse.trash(joinName(listing.path, a.e.name)))
          }}
        />
      )}
    </aside>
  )
}

function AskDialog({
  ask,
  onCancel,
  onDone,
}: {
  ask: { kind: 'mkdir' } | { kind: 'rename'; e: Entry } | { kind: 'trash'; e: Entry }
  onCancel: () => void
  onDone: (name: string) => void
}) {
  const [name, setName] = useState(ask.kind === 'rename' ? ask.e.name : '')
  if (ask.kind === 'trash') {
    return (
      <Dialog title={`Move “${ask.e.name}” to the Trash?`} onClose={onCancel}>
        <p className="small muted">It goes to the computer’s Trash (Recycle Bin on Windows), where it can be put back.</p>
        <div className="actions">
          <button onClick={onCancel}>Cancel</button>
          <button className="primary danger" onClick={() => onDone('')}>
            Move to Trash
          </button>
        </div>
      </Dialog>
    )
  }
  return (
    <Dialog title={ask.kind === 'mkdir' ? 'New folder' : 'Rename'} onClose={onCancel}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim()) onDone(name.trim())
        }}
      >
        <input className="wide" autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" />
        <div className="actions">
          <button type="button" onClick={onCancel}>
            Cancel
          </button>
          <button className="primary" type="submit" disabled={!name.trim()}>
            {ask.kind === 'mkdir' ? 'Make' : 'Rename'}
          </button>
        </div>
      </form>
    </Dialog>
  )
}
