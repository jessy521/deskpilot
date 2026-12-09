import { type FormEvent, lazy, Suspense, useState } from 'react'
import { x25519Supported } from './e2ee'
import { type GuestSession, type InviteLink, parseInvite, startGuest } from './guest'

const Session = lazy(() => import('./Session'))

/** /app/join/<id>#…: someone invited you to see their computer. A name, then wait to be let in, then the screen. */
export default function JoinPage({ id, fragment }: { id: string; fragment: string }) {
  const [link] = useState<InviteLink | null>(() => parseInvite(id, fragment))
  const [name, setName] = useState('')
  const [guest, setGuest] = useState<GuestSession | null>(null)
  const [left, setLeft] = useState(false)
  const [error, setError] = useState('')

  async function join(e: FormEvent) {
    e.preventDefault()
    if (!link || !name.trim()) return
    if (!(await x25519Supported())) {
      setError('This browser is too old for Lapwing. Please update it (Chrome, Edge, Firefox or Safari 17 and later).')
      return
    }
    try {
      setGuest(await startGuest(link, name))
    } catch (err) {
      setError((err as Error).message)
    }
  }

  if (!link) {
    return (
      <main className="shell narrow">
        <h1 className="brand">Lapwing</h1>
        <div className="card">
          <h2>This invite link is incomplete</h2>
          <p className="muted">Ask the person who sent it to copy the whole link again (it's long: everything after # is needed).</p>
        </div>
      </main>
    )
  }
  if (left) {
    return (
      <main className="shell narrow">
        <h1 className="brand">Lapwing</h1>
        <div className="card">
          <h2>You left</h2>
          <p className="muted">You're no longer seeing {link.computerName}. You can close this page.</p>
        </div>
      </main>
    )
  }
  if (guest) {
    return (
      <div className="app guest">
        <main className="main">
          <Suspense fallback={<div className="session"><div className="overlay">Loading…</div></div>}>
            <Session deviceId={link.deviceId} guest={{ ...guest, onLeave: () => setLeft(true) }} />
          </Suspense>
        </main>
      </div>
    )
  }
  return (
    <main className="shell narrow">
      <h1 className="brand">Lapwing</h1>
      <p className="muted">
        You were invited to see the screen of <strong>{link.computerName}</strong>
        {link.control ? ' and use some of its apps' : ''}. Nothing to install; it's end-to-end encrypted.
      </p>
      <form className="card" onSubmit={join}>
        <label>
          Your name (shown to them when they let you in)
          <input type="text" autoFocus required maxLength={40} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="primary" disabled={!name.trim()}>
          Ask to join
        </button>
      </form>
      <p className="muted small">They see your name and choose whether to let you in. You can leave any time.</p>
    </main>
  )
}
