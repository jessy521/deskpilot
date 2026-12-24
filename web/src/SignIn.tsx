import { type FormEvent, useState } from 'react'
import { InstallHint } from './InstallHint'
import { login, register } from './api'

export default function SignIn({ pairing }: { pairing: boolean }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [creating, setCreating] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await (creating ? register : login)(email, password)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="shell narrow">
      <h1 className="brand">Lapwing</h1>
      <p className="muted">
        {pairing
          ? 'Sign in to the Lapwing account your computer is on, to pair this browser with it.'
          : 'Reach your computers from this browser, end-to-end encrypted.'}
      </p>
      {!pairing && <InstallHint />}
      <form className="card" onSubmit={submit}>
        <label>
          Email
          <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete={creating ? 'new-password' : 'current-password'}
            required
            minLength={creating ? 8 : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="primary" disabled={busy}>
          {busy ? 'Please wait…' : creating ? 'Create account' : 'Sign in'}
        </button>
      </form>
      <p className="muted small">
        {creating ? 'Already have an account? ' : 'New to Lapwing? '}
        <button className="link" onClick={() => setCreating(!creating)}>
          {creating ? 'Sign in' : 'Create an account'}
        </button>
      </p>
    </main>
  )
}
