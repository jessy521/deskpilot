import { useEffect, useRef, useState } from 'react'
import { go } from './App'
import { parsePairing, pairWith } from './pair'

/** /app/pair#…: pairs this browser with the computer that made the link, then opens the list. */
export default function PairPage({ fragment }: { fragment: string }) {
  const [state, setState] = useState<{ error?: string; done?: string }>({})
  const started = useRef(false)

  useEffect(() => {
    if (started.current) return
    started.current = true
    const link = parsePairing(fragment)
    if (!link) {
      setState({ error: 'This pairing link is incomplete. Copy the whole link from Lapwing on your computer (Devices → Pair a browser…) and try again.' })
      return
    }
    pairWith(link)
      .then(({ name }) => setState({ done: name }))
      .catch((e: Error) => setState({ error: e.message }))
  }, [fragment])

  return (
    <main className="shell narrow">
      <h1 className="brand">Lapwing</h1>
      {state.error ? (
        <div className="card">
          <h2>Pairing didn't work</h2>
          <p className="error">{state.error}</p>
          <button onClick={() => go('/')}>Back to my computers</button>
        </div>
      ) : state.done ? (
        <div className="card">
          <h2>{state.done} is paired</h2>
          <p className="muted">
            This browser can now reach it, end-to-end encrypted, with the access chosen on the computer.
          </p>
          <button className="primary" onClick={() => go('/')}>
            Open my computers
          </button>
        </div>
      ) : (
        <div className="card">
          <p>Pairing with your computer…</p>
        </div>
      )}
    </main>
  )
}
