import { useEffect, useRef, useState } from 'react'
import { go } from './App'
import { isIOS, isStandalone } from './device'
import { parsePairing, pairWith } from './pair'

/** /app/pair#…: pairs this browser with the computer that made the link, then opens the list. */
export default function PairPage({ fragment }: { fragment: string }) {
  const [state, setState] = useState<{ error?: string; done?: string }>({})
  const started = useRef(false)
  // the iPhone's Camera opens pairing links in Safari, but the Home Screen app keeps its own pairings: ask first,
  // as a link works only once
  const [asking, setAsking] = useState(() => isIOS() && !isStandalone())

  useEffect(() => {
    if (asking || started.current) return
    started.current = true
    const link = parsePairing(fragment)
    if (!link) {
      setState({ error: 'This pairing link is incomplete. Copy the whole link from Lapwing on your computer (Devices → Pair a browser…) and try again.' })
      return
    }
    pairWith(link)
      .then(({ name }) => setState({ done: name }))
      .catch((e: Error) => setState({ error: e.message }))
  }, [fragment, asking])

  return (
    <main className="shell narrow">
      <h1 className="brand">Lapwing</h1>
      {asking ? (
        <div className="card">
          <h2>Pair Safari, or the Home Screen app?</h2>
          <p className="muted">
            If Lapwing is on your Home Screen, open it there and tap <b>Pair computer</b> to scan this code: it’s paired
            separately from the browser.
          </p>
          <button className="primary" onClick={() => setAsking(false)}>
            Pair this browser
          </button>
          <button onClick={() => go('/')}>Not now</button>
        </div>
      ) : state.error ? (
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
