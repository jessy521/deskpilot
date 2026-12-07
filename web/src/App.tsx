import { lazy, Suspense, useEffect, useState, useSyncExternalStore } from 'react'
import { auth } from './api'
import JoinPage from './JoinPage'
import PairPage from './PairPage'
import Settings from './Settings'
import { Home, Shell } from './Shell'
import SignIn from './SignIn'

/** Plain history routing under /app: /app, /app/pair#…, /app/c/<deviceId>, /app/settings. */
export function go(path: string) {
  history.pushState(null, '', `/app${path}`)
  dispatchEvent(new PopStateEvent('popstate'))
}

function usePath() {
  const [path, setPath] = useState(location.pathname)
  useEffect(() => {
    const on = () => setPath(location.pathname)
    addEventListener('popstate', on)
    return () => removeEventListener('popstate', on)
  }, [])
  return path.replace(/^\/app/, '') || '/'
}

// the screen needs LiveKit (most of the download): load it only when a computer is opened
const Session = lazy(() => import('./Session'))

const useSignedIn = () => useSyncExternalStore(auth.subscribe, () => auth.signedIn)

export default function App() {
  const path = usePath()
  const signedIn = useSignedIn()
  // the pairing fragment holds the secret: keep it in memory (it must survive signing in) and take it out of
  // the address bar and history at once
  const [pairing] = useState(() => (path === '/pair' ? location.hash : ''))
  // an invite link (/app/join/<id>#secret…): same, and no account needed
  const [inviteFragment] = useState(() => (path.startsWith('/join/') ? location.hash : ''))
  useEffect(() => {
    if (location.hash) history.replaceState(null, '', location.pathname)
  }, [])

  const join = path.match(/^\/join\/([\w-]+)$/)
  if (join) return <JoinPage id={join[1]} fragment={inviteFragment} />
  if (!signedIn) return <SignIn pairing={!!pairing} />
  if (path === '/pair') return <PairPage fragment={pairing} />
  const m = path.match(/^\/c\/([\w-]+)$/)
  return (
    <Shell path={path}>
      {m ? (
        <Suspense fallback={<div className="session"><div className="overlay">Loading…</div></div>}>
          <Session key={m[1]} deviceId={m[1]} />
        </Suspense>
      ) : path === '/settings' ? (
        <Settings />
      ) : (
        <Home />
      )}
    </Shell>
  )
}
